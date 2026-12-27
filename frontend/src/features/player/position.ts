// SPDX-License-Identifier: AGPL-3.0-only

import { useSyncExternalStore } from "react";

/** The player's per-device memory (architecture §12): the position of each
    audio digest and episode, and the one speed of all that plays. */

export const SKIP_SECONDS = 15;
export const SAVE_EVERY_SECONDS = 15;
export const MIN_SPEED = 0.5;
export const MAX_SPEED = 2;
export const SPEED_STEP = 0.1;

/** `rate` on the speed's steps: 0.5 to 2 by 0.1, the nearest one. */
export function toSpeed(rate: number): number {
	// Tenths, counted whole: 1.75 / 0.1 is 17.4999…
	return Math.min(Math.max(Math.round(rate * 10) / 10, MIN_SPEED), MAX_SPEED);
}

const RATE_KEY = "feedora.player.rate";

/** Where a position is kept: an audio digest's part by its id and number
    (part 1 under the id alone, as a digest's one file was), an episode's by
    its file's address. */
export type Kept =
	| { kind: "digest"; id: number; part: number }
	| { kind: "episode"; url: string };

function positionKey(kept: Kept) {
	if (kept.kind === "episode") return `feedora.player.episode.${kept.url}`;
	const part = kept.part === 1 ? "" : `.${kept.part}`;
	return `feedora.player.digest.${kept.id}${part}`;
}

export function readPosition(kept: Kept): number {
	try {
		const position = Number(localStorage.getItem(positionKey(kept)));
		return Number.isFinite(position) && position > 0 ? position : 0;
	} catch {
		return 0;
	}
}

export function storePosition(kept: Kept, seconds: number): void {
	try {
		localStorage.setItem(positionKey(kept), String(Math.floor(seconds)));
	} catch {
		// Not kept: it starts from the beginning next time.
	}
}

export function clearPosition(kept: Kept): void {
	try {
		localStorage.removeItem(positionKey(kept));
	} catch {}
}

export function readRate(): number {
	try {
		const rate = Number(localStorage.getItem(RATE_KEY) || 1);
		// One kept between steps, as 1.75 was, goes to the nearest.
		return Number.isFinite(rate) && rate > 0 ? toSpeed(rate) : 1;
	} catch {
		return 1;
	}
}

const rateListeners = new Set<() => void>();

/** Keeps `rate` on this device; what plays and the bar follow. */
export function storeRate(rate: number): void {
	try {
		localStorage.setItem(RATE_KEY, String(toSpeed(rate)));
	} catch {}
	for (const listener of rateListeners) listener();
}

/** Calls `listener` on each change of the rate; returns how to stop. */
export function onRate(listener: () => void): () => void {
	rateListeners.add(listener);
	return () => rateListeners.delete(listener);
}

/** The rate, kept up to date. */
export function useRate(): number {
	return useSyncExternalStore(onRate, readRate);
}

/** "3:05", or "1:02:05" past an hour; "0:00" while unknown. */
export function timeLabel(seconds: number): string {
	const whole = Number.isFinite(seconds) ? Math.max(0, Math.floor(seconds)) : 0;
	const s = String(whole % 60).padStart(2, "0");
	const m = Math.floor(whole / 60) % 60;
	const h = Math.floor(whole / 3600);
	return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`;
}
