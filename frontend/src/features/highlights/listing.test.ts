// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test, vi } from "vitest";
import {
	goToHighlight,
	onGoToHighlight,
	onHighlightList,
	showHighlightList,
} from "./listing";

test("the list asked for before the layer loaded opens once it subscribes", () => {
	showHighlightList(4);
	const listener = vi.fn();
	const stop = onHighlightList(listener);
	expect(listener).toHaveBeenCalledWith(4);
	showHighlightList(5);
	expect(listener).toHaveBeenLastCalledWith(5);
	stop();

	const later = vi.fn();
	onHighlightList(later)();
	expect(later).not.toHaveBeenCalled();
});

test("a highlight to go to waits for its article's layer", () => {
	// The article open now isn't the one asked for.
	const shown = vi.fn((itemId: number) => itemId === 1);
	const stopShown = onGoToHighlight(shown);
	goToHighlight(2, 20);
	expect(shown).toHaveBeenCalledWith(2, 20);
	stopShown();

	const next = vi.fn((itemId: number) => itemId === 2);
	const stopNext = onGoToHighlight(next);
	expect(next).toHaveBeenCalledWith(2, 20);
	stopNext();

	// Taken once: a later layer gets nothing.
	const after = vi.fn(() => true);
	onGoToHighlight(after)();
	expect(after).not.toHaveBeenCalled();
});

test("one asked for is dropped when another article's layer comes", () => {
	goToHighlight(3, 30);
	const other = vi.fn((itemId: number) => itemId === 9);
	onGoToHighlight(other)();
	expect(other).toHaveBeenCalledWith(3, 30);

	const same = vi.fn(() => true);
	onGoToHighlight(same)();
	expect(same).not.toHaveBeenCalled();
});
