import { useSyncExternalStore } from "react";

/** The player's per-device memory (architecture §12): each digest's
    position, and the one speed of audio digests and Listen. */

export const SKIP_SECONDS = 15;
export const SAVE_EVERY_SECONDS = 15;
export const SPEEDS = [0.8, 1, 1.2, 1.5, 1.75, 2] as const;

const RATE_KEY = "feedora.player.rate";

function positionKey(id: number) {
	return `feedora.player.digest.${id}`;
}

export function readPosition(id: number): number {
	try {
		const position = Number(localStorage.getItem(positionKey(id)));
		return Number.isFinite(position) && position > 0 ? position : 0;
	} catch {
		return 0;
	}
}

export function storePosition(id: number, seconds: number): void {
	try {
		localStorage.setItem(positionKey(id), String(Math.floor(seconds)));
	} catch {
		// Not kept: it starts from the beginning next time.
	}
}

export function clearPosition(id: number): void {
	try {
		localStorage.removeItem(positionKey(id));
	} catch {}
}

export function readRate(): number {
	try {
		const rate = Number(localStorage.getItem(RATE_KEY));
		return (SPEEDS as readonly number[]).includes(rate) ? rate : 1;
	} catch {
		return 1;
	}
}

const rateListeners = new Set<() => void>();

/** Keeps `rate` on this device; what plays and the bar follow. */
export function storeRate(rate: number): void {
	try {
		localStorage.setItem(RATE_KEY, String(rate));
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
