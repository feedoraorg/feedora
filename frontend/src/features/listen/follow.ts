// SPDX-License-Identifier: AGPL-3.0-only

/** Listen's paragraph in view (product §8): the paragraph read is scrolled
    so that its top sits under the top bar when it isn't fully on screen.
    The bars over its pane are its scroll margins (global.css). */

/** A box's edges along the block axis, as getBoundingClientRect's. */
export type Edges = { top: number; bottom: number };

/** The band of `view` left to read in: less the margins at each end. */
function band(view: Edges, margins: Edges): Edges {
	return { top: view.top + margins.top, bottom: view.bottom - margins.bottom };
}

/** How far to scroll `view` down (negative: up) so that the top of `box`
    sits at the band's top; 0 when `box` is fully in the band already, or
    its top is there (one taller than the band). */
export function followBy(view: Edges, box: Edges, margins: Edges): number {
	const { top, bottom } = band(view, margins);
	if (box.top >= top && box.bottom <= bottom) return 0;
	const by = box.top - top;
	return Math.abs(by) < 1 ? 0 : by;
}

/** Whether any of `box` is in `view`, under its bars too: text going
    under a bar is still being followed. */
export function overlaps(view: Edges, box: Edges): boolean {
	return box.bottom > view.top && box.top < view.bottom;
}

/** The nearest ancestor of `element` that scrolls up and down: its pane,
    not a table's wrapper that scrolls only sideways (its overflow-y is
    computed as auto too). */
function paneOf(element: Element): Element | null {
	for (let at = element.parentElement; at; at = at.parentElement) {
		const { overflowY } = getComputedStyle(at);
		if (
			(overflowY === "auto" || overflowY === "scroll") &&
			at.scrollHeight > at.clientHeight
		)
			return at;
	}
	return document.scrollingElement;
}

/** The pane's edges, `element`'s and its scroll margins, or null when it
    isn't laid out (hidden). */
function measure(element: Element) {
	const pane = paneOf(element);
	if (!pane) return null;
	const box = element.getBoundingClientRect();
	if (box.width === 0 && box.height === 0) return null;
	const view =
		pane === document.scrollingElement
			? { top: 0, bottom: innerHeight }
			: pane.getBoundingClientRect();
	const style = getComputedStyle(element);
	const margins = {
		top: Number.parseFloat(style.scrollMarginBlockStart) || 0,
		bottom: Number.parseFloat(style.scrollMarginBlockEnd) || 0,
	};
	return { pane, view, box, margins };
}

/** Whether any of `element` is on screen in its pane. */
export function onScreen(element: Element): boolean {
	const found = measure(element);
	return found ? overlaps(found.view, found.box) : false;
}

/** Scrolls `element`'s pane so that its top sits under the top bar, unless
    it is fully on screen. Smoothly, or at once with reduced motion. */
export function follow(element: Element) {
	const found = measure(element);
	if (!found) return;
	const by = followBy(found.view, found.box, found.margins);
	if (by === 0) return;
	found.pane.scrollBy({
		top: by,
		behavior: matchMedia("(prefers-reduced-motion: reduce)").matches
			? "instant"
			: "smooth",
	});
}
