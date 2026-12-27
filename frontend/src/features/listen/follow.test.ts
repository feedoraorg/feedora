// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import { followBy, overlaps } from "./follow";

// A pane 800 px tall under a 60 px top bar and over a 60 px bottom one.
const view = { top: 100, bottom: 900 };
const margins = { top: 60, bottom: 60 };

test("a paragraph fully on screen stays where it is", () => {
	expect(followBy(view, { top: 160, bottom: 840 }, margins)).toBe(0);
	expect(followBy(view, { top: 400, bottom: 500 }, margins)).toBe(0);
});

test("a paragraph below, or cut by the bottom bar, comes up under the top bar", () => {
	expect(followBy(view, { top: 1200, bottom: 1300 }, margins)).toBe(1040);
	expect(followBy(view, { top: 800, bottom: 880 }, margins)).toBe(640);
});

test("a paragraph above, or cut by the top bar, comes down under it", () => {
	expect(followBy(view, { top: -300, bottom: -200 }, margins)).toBe(-460);
	expect(followBy(view, { top: 140, bottom: 300 }, margins)).toBe(-20);
});

test("a paragraph taller than the screen with its top in place stays", () => {
	expect(followBy(view, { top: 160, bottom: 2000 }, margins)).toBe(0);
	expect(followBy(view, { top: 160.4, bottom: 2000 }, margins)).toBe(0);
});

test("a paragraph is on screen when any of it is in the pane, under a bar too", () => {
	expect(overlaps(view, { top: 860, bottom: 950 })).toBe(true);
	expect(overlaps(view, { top: 0, bottom: 101 })).toBe(true);
	expect(overlaps(view, { top: 900, bottom: 1000 })).toBe(false);
	expect(overlaps(view, { top: 0, bottom: 100 })).toBe(false);
});
