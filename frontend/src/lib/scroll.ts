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
    (positive: down) to `top`, given its own `height` and the `scrollHeight`
    of what it holds (product §5): once it is more than two heights down and
    scrolls up, until it scrolls down again or comes within one height of the
    top. Never in a pane shorter than three heights. */
export function backToTopShown(
	shown: boolean,
	top: number,
	delta: number,
	height: number,
	scrollHeight: number,
): boolean {
	if (scrollHeight < 3 * height || top <= height) return false;
	if (delta > SCROLL_SLOP) return false;
	if (delta < -SCROLL_SLOP) return shown || top > 2 * height;
	return shown;
}
