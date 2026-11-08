import { describe, expect, it } from "vitest";
import { followOf, PULL, pullOf, SETTLE, settled } from "./pull";

const END = { atTop: false, atEnd: true };
const TOP = { atTop: true, atEnd: false };
const BOTH = { atTop: true, atEnd: true };
const MIDDLE = { atTop: false, atEnd: false };

describe("pullOf", () => {
	it("pulls toward Next when pulling up at the end", () => {
		expect(pullOf(END, -50, 0)).toEqual({ step: "next", distance: 50 });
		expect(pullOf(END, 50, 0)).toBeNull();
	});

	it("pulls toward Previous when pulling down at the top", () => {
		expect(pullOf(TOP, 90, 0)).toEqual({ step: "previous", distance: 90 });
		expect(pullOf(TOP, -90, 0)).toBeNull();
	});

	it("goes both ways in an article that fits the screen", () => {
		expect(pullOf(BOTH, -30, 0)?.step).toBe("next");
		expect(pullOf(BOTH, 30, 0)?.step).toBe("previous");
	});

	it("isn't a pull away from the edges", () => {
		expect(pullOf(MIDDLE, -200, 0)).toBeNull();
		expect(pullOf(MIDDLE, 200, 0)).toBeNull();
	});

	it("stops once the article scrolled away from its edge", () => {
		expect(pullOf(END, -50, -20)).toBeNull();
		expect(pullOf(TOP, 50, 20)).toBeNull();
		// A finger's jitter, or the bounce past the edge, keeps it.
		expect(pullOf(END, -50, -4)?.step).toBe("next");
		expect(pullOf(END, -50, 30)?.step).toBe("next");
		expect(pullOf(TOP, 50, -30)?.step).toBe("previous");
	});
});

describe("settled", () => {
	it("lets a touch pull once the article stayed still for SETTLE", () => {
		expect(settled(1000, 1000 + SETTLE)).toBe(true);
		expect(settled(Number.NEGATIVE_INFINITY, 0)).toBe(true);
	});

	it("doesn't right after the article scrolled", () => {
		expect(settled(1000, 1000 + SETTLE - 1)).toBe(false);
		expect(settled(1000, 1050)).toBe(false);
	});
});

describe("followOf", () => {
	it("follows the finger at half its speed", () => {
		expect(followOf(0)).toBe(0);
		expect(followOf(PULL)).toBe(PULL / 2);
	});

	it("stops a little past where letting go opens", () => {
		expect(followOf(PULL * 3)).toBe(followOf(PULL * 1.25));
		expect(followOf(PULL * 3)).toBeGreaterThan(PULL / 2);
	});
});
