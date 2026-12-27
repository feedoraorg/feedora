// SPDX-License-Identifier: AGPL-3.0-only

import { describe, expect, it } from "vitest";
import { backToTopShown } from "./scroll";

describe("backToTopShown", () => {
	it("shows as soon as it scrolls up past the first height", () => {
		expect(backToTopShown(false, 600, -20, 500)).toBe(true);
		expect(backToTopShown(false, 1200, -20, 500)).toBe(true);
	});

	it("stays out while scrolling down, however far", () => {
		expect(backToTopShown(false, 3000, 40, 500)).toBe(false);
	});

	it("hides on scrolling down again", () => {
		expect(backToTopShown(true, 1200, 20, 500)).toBe(false);
	});

	it("waits until the first height is scrolled away", () => {
		expect(backToTopShown(false, 450, -20, 500)).toBe(false);
	});

	it("hides within one height of the top", () => {
		expect(backToTopShown(true, 500, -20, 500)).toBe(false);
	});

	it("ignores a finger's jitter", () => {
		expect(backToTopShown(true, 1200, 5, 500)).toBe(true);
		expect(backToTopShown(false, 1200, -5, 500)).toBe(false);
	});
});
