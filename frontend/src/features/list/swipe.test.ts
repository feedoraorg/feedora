// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import { SLOP, swipeAction, swipeAxis } from "./swipe";

test("a touch is a swipe or a scroll once it moved far enough", () => {
	expect(swipeAxis(SLOP - 1, 0)).toBeNull();
	expect(swipeAxis(6, 6)).toBeNull();
	expect(swipeAxis(SLOP, 0)).toBe("x");
	expect(swipeAxis(-12, 5)).toBe("x");
	expect(swipeAxis(5, -12)).toBe("y");
	// A diagonal start is a scroll: scrolling must never toggle anything.
	expect(swipeAxis(8, 8)).toBe("y");
});

test("a row acts past a third of its width, at most 120 px", () => {
	expect(swipeAction(120, 390)).toBe("read");
	expect(swipeAction(-120, 390)).toBe("star");
	expect(swipeAction(100, 390)).toBeNull();
	expect(swipeAction(-100, 300)).toBe("star");
	expect(swipeAction(119, 1000)).toBeNull();
	expect(swipeAction(120, 1000)).toBe("read");
	expect(swipeAction(0, 390)).toBeNull();
});
