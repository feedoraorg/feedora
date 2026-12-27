// SPDX-License-Identifier: AGPL-3.0-only

import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { IDLE_AFTER, type Page, startReadingTimer } from "./readingTimer";

const SECOND = 1000;

/** A stand-in for the document, which a test hides and shows. */
class FakePage extends EventTarget implements Page {
	visibilityState: DocumentVisibilityState = "visible";

	show(state: DocumentVisibilityState) {
		this.visibilityState = state;
		this.dispatchEvent(new Event("visibilitychange"));
	}

	input(type = "pointermove") {
		this.dispatchEvent(new Event(type));
	}
}

let page: FakePage;
let reports: number[];

beforeEach(() => {
	vi.useFakeTimers();
	page = new FakePage();
	reports = [];
});

afterEach(() => {
	vi.useRealTimers();
});

function start() {
	return startReadingTimer(page, (seconds) => reports.push(seconds));
}

test("closing the article reports the seconds it was open", () => {
	const stop = start();
	vi.advanceTimersByTime(42 * SECOND);
	stop();
	expect(reports).toEqual([42]);
});

test("the timer pauses 60 s after the last input, and input resumes it", () => {
	const stop = start();
	vi.advanceTimersByTime(10 * SECOND);
	page.input("scroll");
	// 10 s, then 60 s after the scroll; the next 30 s don't count.
	vi.advanceTimersByTime(IDLE_AFTER + 30 * SECOND);
	page.input("keydown");
	vi.advanceTimersByTime(5 * SECOND);
	page.input("pointerdown");
	vi.advanceTimersByTime(5 * SECOND);
	stop();
	expect(reports).toEqual([80]);
});

test("each input type keeps the timer running", () => {
	const stop = start();
	for (const type of ["scroll", "keydown", "pointerdown", "pointermove"]) {
		vi.advanceTimersByTime(50 * SECOND);
		page.input(type);
	}
	vi.advanceTimersByTime(50 * SECOND);
	stop();
	expect(reports).toEqual([250]);
});

test("other events don't count as input", () => {
	const stop = start();
	vi.advanceTimersByTime(50 * SECOND);
	page.input("focus");
	vi.advanceTimersByTime(50 * SECOND);
	stop();
	expect(reports).toEqual([60]);
});

test("hiding the page reports, and only visible time counts", () => {
	const stop = start();
	vi.advanceTimersByTime(20 * SECOND);
	page.show("hidden");
	expect(reports).toEqual([20]);
	// Away for long; coming back counts as input.
	vi.advanceTimersByTime(10 * IDLE_AFTER);
	page.show("visible");
	vi.advanceTimersByTime(15 * SECOND);
	stop();
	expect(reports).toEqual([20, 15]);
});

test("input while the page is hidden doesn't count", () => {
	const stop = start();
	page.show("hidden");
	page.input();
	vi.advanceTimersByTime(30 * SECOND);
	stop();
	expect(reports).toEqual([]);
});

test("an article opened in a hidden page counts once the page shows", () => {
	page.visibilityState = "hidden";
	const stop = start();
	vi.advanceTimersByTime(30 * SECOND);
	page.show("visible");
	vi.advanceTimersByTime(3 * SECOND);
	stop();
	expect(reports).toEqual([3]);
});

test("the rest of a second goes to the next report", () => {
	const stop = start();
	vi.advanceTimersByTime(1500);
	page.show("hidden");
	page.show("visible");
	vi.advanceTimersByTime(600);
	stop();
	expect(reports).toEqual([1, 1]);
});

test("less than a second reports nothing", () => {
	const stop = start();
	vi.advanceTimersByTime(900);
	page.show("hidden");
	stop();
	expect(reports).toEqual([]);
});

test("after stopping, input and hiding report nothing more", () => {
	const stop = start();
	vi.advanceTimersByTime(5 * SECOND);
	stop();
	vi.advanceTimersByTime(5 * SECOND);
	page.input();
	page.show("hidden");
	expect(reports).toEqual([5]);
});
