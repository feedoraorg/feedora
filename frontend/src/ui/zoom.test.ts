// SPDX-License-Identifier: AGPL-3.0-only

import { describe, expect, it } from "vitest";
import { FITTED, MAX_SCALE, within, zoomAt } from "./zoom";

describe("zoomAt", () => {
	it("keeps the point under the fingers in place", () => {
		const view = zoomAt(FITTED, 2, { x: 50, y: 20 });
		expect(view).toEqual({ scale: 2, x: -50, y: -20 });
		// The image point at 50, 20 is drawn at 50, 20 again.
		expect(view.x + 2 * 50).toBe(50);
	});

	it("moves that point with the fingers", () => {
		expect(zoomAt(FITTED, 1, { x: 50, y: 20 }, { x: 80, y: 10 })).toEqual({
			scale: 1,
			x: 30,
			y: -10,
		});
	});

	it("stays between fitted and the maximum", () => {
		expect(zoomAt(FITTED, 10, { x: 0, y: 0 }).scale).toBe(MAX_SCALE);
		expect(zoomAt({ scale: 2, x: 0, y: 0 }, 0.1, { x: 0, y: 0 }).scale).toBe(1);
	});
});

describe("within", () => {
	const box = { x: 100, y: 200, width: 200, height: 100 };
	const screen = { width: 400, height: 500 };

	it("centers an image smaller than the screen", () => {
		expect(within({ scale: 1, x: 37, y: -12 }, box, screen)).toEqual(FITTED);
		// 300 px tall: centered at 100 from the top, 100 above the fitted box.
		expect(within({ scale: 3, x: -300, y: 0 }, box, screen).y).toBe(-100);
	});

	it("keeps a larger image over the whole screen", () => {
		// 600 px wide on a 400 px screen: its left edge between -200 and 0.
		const view = (x: number) => within({ scale: 3, x, y: 0 }, box, screen).x;
		expect(view(50)).toBe(-100);
		expect(view(-500)).toBe(-300);
		expect(view(-200)).toBe(-200);
	});
});
