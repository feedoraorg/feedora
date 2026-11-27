import { describe, expect, it } from "vitest";
import { backToTopShown } from "./scroll";

describe("backToTopShown", () => {
	it("shows on scrolling up past two heights", () => {
		expect(backToTopShown(false, 1200, -20, 500, 5000)).toBe(true);
	});

	it("stays out while scrolling down, however far", () => {
		expect(backToTopShown(false, 3000, 40, 500, 5000)).toBe(false);
	});

	it("hides on scrolling down again", () => {
		expect(backToTopShown(true, 1200, 20, 500, 5000)).toBe(false);
	});

	it("waits for more than two heights before showing", () => {
		expect(backToTopShown(false, 900, -20, 500, 5000)).toBe(false);
	});

	it("stays while scrolling up between one and two heights", () => {
		expect(backToTopShown(true, 700, -20, 500, 5000)).toBe(true);
	});

	it("hides within one height of the top", () => {
		expect(backToTopShown(true, 500, -20, 500, 5000)).toBe(false);
	});

	it("ignores a finger's jitter", () => {
		expect(backToTopShown(true, 1200, 5, 500, 5000)).toBe(true);
		expect(backToTopShown(false, 1200, -5, 500, 5000)).toBe(false);
	});

	it("never shows in a pane shorter than three heights", () => {
		expect(backToTopShown(false, 1100, -20, 500, 1400)).toBe(false);
	});
});
