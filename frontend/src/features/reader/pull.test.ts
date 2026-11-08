import { describe, expect, it } from "vitest";
import { pullOf } from "./pull";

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
