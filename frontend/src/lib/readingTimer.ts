// SPDX-License-Identifier: AGPL-3.0-only

// Active reading time of the open article (architecture §10.5), a ranking
// signal from v0.3.
import type { ReadingTime } from "./apiTypes";

/** Time without scroll, key or pointer input after which the timer pauses. */
export const IDLE_AFTER = 60_000;
// The most the route takes at once.
const MAX_SECONDS = 24 * 60 * 60;
const INPUTS = ["scroll", "keydown", "pointerdown", "pointermove"] as const;

/** The document, or a stand-in in tests. */
export type Page = EventTarget & {
	readonly visibilityState: DocumentVisibilityState;
};

/** Counts the active time of an article opened now: while the page is
    visible, up to `IDLE_AFTER` after the last input. Opening the article and
    coming back to the page count as input. `report` gets the whole seconds
    not reported yet each time the page is hidden, and once more from the
    returned stop, when the article closes; the rest of a second is kept for
    the next report, then dropped. */
export function startReadingTimer(
	page: Page,
	report: (seconds: number) => void,
): () => void {
	let visible = page.visibilityState === "visible";
	let countedUntil = performance.now();
	let lastInput = countedUntil;
	// Counted milliseconds not reported yet.
	let pending = 0;

	const count = () => {
		const now = performance.now();
		if (visible) {
			pending += Math.max(
				0,
				Math.min(now, lastInput + IDLE_AFTER) - countedUntil,
			);
		}
		countedUntil = now;
		return now;
	};
	const flush = () => {
		count();
		const seconds = Math.floor(pending / 1000);
		if (seconds === 0) return;
		pending -= seconds * 1000;
		report(Math.min(seconds, MAX_SECONDS));
	};
	const onInput = () => {
		lastInput = count();
	};
	const onVisibility = () => {
		if (page.visibilityState === "visible") {
			visible = true;
			countedUntil = lastInput = performance.now();
		} else if (visible) {
			flush();
			visible = false;
		}
	};

	// Capturing, since an element's scroll doesn't bubble.
	const options = { capture: true, passive: true };
	for (const type of INPUTS) page.addEventListener(type, onInput, options);
	page.addEventListener("visibilitychange", onVisibility);
	return () => {
		for (const type of INPUTS) page.removeEventListener(type, onInput, options);
		page.removeEventListener("visibilitychange", onVisibility);
		flush();
	};
}

/** Sends an article's reading seconds in a beacon, which also leaves with a
    closing page. */
export function sendReadingTime(itemId: number, seconds: number) {
	// A JSON Blob, as the route reads it; sendBeacon sends a plain string as
	// text/plain.
	const time: ReadingTime = { seconds };
	const body = new Blob([JSON.stringify(time)], {
		type: "application/json",
	});
	navigator.sendBeacon(`/api/items/${itemId}/reading-time`, body);
}
