import { useSyncExternalStore } from "react";
import { readPosition, readRate, storePosition } from "./position";

/** What the player bar plays: one audio digest for now (architecture §12).
    This module, with ./position, is all the app loads until something
    plays: the bar itself loads then. It owns the app's one audio element,
    so that a press of Play starts it within the press, as Safari requires. */
export type Playing = { kind: "digest"; id: number; title: string };

let playing: Playing | null = null;
let audio: HTMLAudioElement | null = null;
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

/** Keeps where `playing` is, unless it ended or never started. */
function keepPosition() {
	if (playing && audio && !audio.ended && audio.currentTime > 0)
		storePosition(playing.id, audio.currentTime);
}

/** Plays `next` in the bar, in place of what plays, from where it was left
    on this device; the same again resumes it. */
export function play(next: Playing): void {
	const element = audioElement();
	if (playing?.id !== next.id) {
		keepPosition();
		element.src = `/api/digests/${next.id}/audio.mp3`;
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
	// The Play pressed last: the bar's own controls don't call this.
	if (document.activeElement instanceof HTMLElement)
		before = document.activeElement;
	element.defaultPlaybackRate = readRate();
	element.playbackRate = element.defaultPlaybackRate;
	element.play().catch(() => {});
	set(next);
}

/** Closes the bar, stopping what plays; the focus goes back to the Play
    last pressed, if it's still there. */
export function closePlayer(): void {
	keepPosition();
	if (audio) {
		audio.pause();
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
