import { useSyncExternalStore } from "react";
import { onRate, readPosition, readRate, storePosition } from "./position";

/** What the player bar plays (architecture §12): an audio digest, or a
    text read by Listen (features/listen), whose `key` names it there.
    This module, with ./position, is all the app loads until something
    plays: the bar itself loads then. It owns the app's one audio element,
    so that a press of Play starts it within the press, as Safari requires. */
export type Playing =
	| { kind: "digest"; id: number; title: string }
	| {
			kind: "listen";
			key: string;
			title: string;
			href: string;
			/** Counts the presses of Listen, so that the same text again starts
			    over. */
			press: number;
	  };

let playing: Playing | null = null;
let audio: HTMLAudioElement | null = null;
// Stops Listen: set once Listen has loaded (features/listen).
let stopListen: (() => void) | null = null;
let presses = 0;
// The Play last pressed, which gets the focus back when the bar closes.
let before: HTMLElement | null = null;
const listeners = new Set<() => void>();

function set(next: Playing | null) {
	playing = next;
	for (const listener of listeners) listener();
}

/** The app's audio element, made on the first play. */
export function audioElement(): HTMLAudioElement {
	if (!audio) {
		audio = new Audio();
		audio.preload = "metadata";
	}
	return audio;
}

// The speed, from wherever it is set, applies to the audio at once.
onRate(() => {
	if (!audio) return;
	audio.defaultPlaybackRate = readRate();
	audio.playbackRate = audio.defaultPlaybackRate;
});

/** Keeps where the digest playing is, unless it ended or never started. */
function keepPosition() {
	if (
		playing?.kind === "digest" &&
		audio &&
		!audio.ended &&
		audio.currentTime > 0
	)
		storePosition(playing.id, audio.currentTime);
}

/** Stops what plays, keeping a digest's position. */
function stop() {
	keepPosition();
	audio?.pause();
	if (playing?.kind === "listen") stopListen?.();
}

/** The control pressed last, which gets the focus back when the bar closes;
    the bar's own controls don't start anything. */
function remember() {
	if (document.activeElement instanceof HTMLElement)
		before = document.activeElement;
}

/** Plays `next` in the bar, in place of what plays, from where it was left
    on this device; the same again resumes it. */
export function play(next: Extract<Playing, { kind: "digest" }>): void {
	const element = audioElement();
	if (playing?.kind !== "digest" || playing.id !== next.id) {
		stop();
		element.src = `/api/digests/${next.id}/audio`;
		const position = readPosition(next.id);
		element.addEventListener(
			"loadedmetadata",
			() => {
				// Unless at its very end.
				if (position > 0 && position < element.duration - 1)
					element.currentTime = position;
			},
			{ once: true },
		);
	}
	remember();
	element.defaultPlaybackRate = readRate();
	element.playbackRate = element.defaultPlaybackRate;
	element.play().catch(() => {});
	set(next);
}

/** Shows Listen for `next` in the bar, in place of what plays: the bar
    (features/listen/ListenBar) loads Listen and reads it. */
export function listen(
	next: Omit<Extract<Playing, { kind: "listen" }>, "kind" | "press">,
): void {
	stop();
	remember();
	presses += 1;
	set({ kind: "listen", ...next, press: presses });
}

/** How Listen stops when something else starts or the bar closes. */
export function onListenStop(stopping: () => void): void {
	stopListen = stopping;
}

/** Closes the bar, stopping what plays; the focus goes back to the control
    last pressed, if it's still there. */
export function closePlayer(): void {
	stop();
	if (audio?.getAttribute("src")) {
		audio.removeAttribute("src");
		audio.load();
	}
	set(null);
	if (before?.isConnected) before.focus();
	before = null;
}

function subscribe(listener: () => void) {
	listeners.add(listener);
	return () => listeners.delete(listener);
}

/** What the bar plays. */
export function usePlaying(): Playing | null {
	return useSyncExternalStore(subscribe, () => playing);
}
