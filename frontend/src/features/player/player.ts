// SPDX-License-Identifier: AGPL-3.0-only

import { useSyncExternalStore } from "react";
import {
	type Kept,
	onRate,
	readPosition,
	readRate,
	storePosition,
} from "./position";

/** What the player bar plays (architecture §12): a part (an episode, from
    1) of an audio digest, an article's audio file (an episode), or a text read by Listen
    (features/listen), whose `key` names it there.
    This module, with ./position, is all the app loads until something
    plays: the bar itself loads then. It owns the app's one audio element,
    so that a press of Play starts it within the press, as Safari requires. */
export type Playing =
	| {
			kind: "digest";
			id: number;
			part: number;
			title: string;
			/** Play all's episodes, in order, each with its title: the next
			    plays when one ends, and the bar moves between them. */
			queue?: readonly Episodic[];
	  }
	| {
			kind: "episode";
			/** The audio file, https. */
			url: string;
			/** Its address as published, which Open file opens. */
			published: string;
			title: string;
			/** The article it belongs to. */
			href: string;
	  }
	| {
			kind: "listen";
			key: string;
			title: string;
			href: string;
			/** Counts the presses of Listen, so that the same text again starts
			    over. */
			press: number;
	  };

/** An episode of Play all. */
export type Episodic = { part: number; title: string };

let playing: Playing | null = null;
let audio: HTMLAudioElement | null = null;
// Stop and pause Listen: set once Listen has loaded (features/listen).
let stopListen: (() => void) | null = null;
let pauseListen: (() => void) | null = null;
let presses = 0;
// The Play last pressed, which gets the focus back when the bar closes.
let before: HTMLElement | null = null;
// The browser refused the last Play, with no error of the file's: such as an
// episode that follows another in a tab it lets start nothing.
let refused = false;
const listeners = new Set<() => void>();

function setRefused(next: boolean) {
	refused = next;
	for (const listener of listeners) listener();
}

function set(next: Playing | null) {
	playing = next;
	for (const listener of listeners) listener();
}

/** The app's audio element, made on the first play. */
export function audioElement(): HTMLAudioElement {
	if (!audio) {
		audio = new Audio();
		audio.preload = "metadata";
		// However it starts (Play, the bar, the lock screen), a video in
		// the reader pauses.
		audio.addEventListener("play", pauseVideos);
		audio.addEventListener("loadedmetadata", goToPosition);
		// Such as on a lost connection. An element that failed still counts as
		// playing.
		audio.addEventListener("error", () => {
			keepPosition();
			audio?.pause();
		});
		// Play all goes on with the next episode.
		audio.addEventListener("ended", () => {
			if (episodeAt(1)) playEpisode(1);
		});
	}
	return audio;
}

// The speed, from wherever it is set, applies to the audio at once.
onRate(() => {
	if (!audio) return;
	audio.defaultPlaybackRate = readRate();
	audio.playbackRate = audio.defaultPlaybackRate;
});

/** What plays from a file, in the app's audio element. */
export type FilePlaying = Extract<Playing, { kind: "digest" | "episode" }>;

/** Where the position of what plays from a file is kept. */
export function kept(playing: FilePlaying): Kept {
	return playing.kind === "digest"
		? { kind: "digest", id: playing.id, part: playing.part }
		: { kind: "episode", url: playing.url };
}

function fileOf(playing: FilePlaying): string {
	return playing.kind === "digest"
		? `/api/digests/${playing.id}/episodes/${playing.part}/audio`
		: playing.url;
}

/** Keeps where the file playing is, unless it ended or never started. */
function keepPosition() {
	if (
		playing &&
		playing.kind !== "listen" &&
		audio &&
		!audio.ended &&
		audio.currentTime > 0
	)
		storePosition(kept(playing), audio.currentTime);
}

/** Goes to where the file playing was left on this device, unless that is its
    very end. */
function goToPosition() {
	if (!audio || !playing || playing.kind === "listen") return;
	const position = readPosition(kept(playing));
	if (position > 0 && position < audio.duration - 1)
		audio.currentTime = position;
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
    on this device; the same again resumes it. A video playing in the reader
    pauses. */
export function play(next: FilePlaying): void {
	const element = audioElement();
	if (
		playing?.kind !== next.kind ||
		fileOf(playing as FilePlaying) !== fileOf(next)
	) {
		stop();
		element.src = fileOf(next);
	}
	remember();
	element.defaultPlaybackRate = readRate();
	element.playbackRate = element.defaultPlaybackRate;
	resume();
	set(next);
}

/** Goes on with the file in the audio element; one that failed is loaded
    again. */
export function resume(): void {
	const element = audioElement();
	if (element.error) element.load();
	setRefused(false);
	const { src } = element;
	element.play().catch((error: DOMException) => {
		// Pausing, closing or another file ends it with an AbortError.
		if (error.name !== "AbortError" && element.src === src) setRefused(true);
	});
}

/** Play all's episode `step` away from the one playing, if any. */
export function episodeAt(step: 1 | -1): Episodic | null {
	if (playing?.kind !== "digest" || !playing.queue) return null;
	const { part, queue } = playing;
	const at = queue.findIndex((episode) => episode.part === part);
	return at < 0 ? null : (queue[at + step] ?? null);
}

/** Plays Play all's previous or next episode, from where it was left. */
export function playEpisode(step: 1 | -1): void {
	const next = episodeAt(step);
	if (playing?.kind !== "digest" || !next) return;
	const focus = before;
	play({ ...playing, part: next.part, title: next.title });
	// Its own controls moved on: Close still returns to the Play pressed.
	before = focus;
}

/** Pauses the videos playing in the reader, as the bar starts. */
export function pauseVideos(): void {
	for (const video of document.querySelectorAll("video")) video.pause();
}

/** Pauses what the bar plays, file or Listen, as a video starts in the
    reader. */
export function pausePlayer(): void {
	audio?.pause();
	if (playing?.kind === "listen") pauseListen?.();
}

/** Shows Listen for `next` in the bar, in place of what plays: the bar
    (features/listen/controls) loads Listen and reads it. */
export function listen(
	next: Omit<Extract<Playing, { kind: "listen" }>, "kind" | "press">,
): void {
	stop();
	remember();
	presses += 1;
	set({ kind: "listen", ...next, press: presses });
}

/** How Listen stops when something else starts or the bar closes, and
    pauses when a video starts. */
export function onListenStop(stopping: () => void, pausing: () => void): void {
	stopListen = stopping;
	pauseListen = pausing;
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

/** Whether the browser refused the last Play. */
export function useRefused(): boolean {
	return useSyncExternalStore(subscribe, () => refused);
}

/** What the bar plays. */
export function usePlaying(): Playing | null {
	return useSyncExternalStore(subscribe, () => playing);
}
