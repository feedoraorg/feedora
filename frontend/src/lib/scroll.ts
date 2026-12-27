// SPDX-License-Identifier: AGPL-3.0-only

/** Scrolling by less than this, as a finger's jitter, changes nothing. */
export const SCROLL_SLOP = 8;

/** Scrolls `pane` to its top: smoothly, or at once with reduced motion. */
export function scrollToTop(pane: Element | null | undefined) {
	pane?.scrollTo({
		top: 0,
		behavior: matchMedia("(prefers-reduced-motion: reduce)").matches
			? "instant"
			: "smooth",
	});
}

/** Whether Back to the top shows after the pane scrolled by `delta` pixels
    (positive: down) to `top`, given its own `height` (product §5): as soon
    as it scrolls up past its first height, until it scrolls down again or
    comes within one height of the top. */
export function backToTopShown(
	shown: boolean,
	top: number,
	delta: number,
	height: number,
): boolean {
	if (top <= height || delta > SCROLL_SLOP) return false;
	return delta < -SCROLL_SLOP || shown;
}
