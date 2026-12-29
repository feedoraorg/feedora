// SPDX-License-Identifier: AGPL-3.0-only

/** Puts the code and tables of `body` wider than their box in the Tab order,
    so that the arrow keys scroll them: Safari, unlike Chrome and Firefox,
    leaves a scrolling box out. Followed as the width changes; measured by the
    observer, after the layout, so that it forces none. */
export function tabToScrollers(body: Element): () => void {
	const observer = new ResizeObserver((entries) => {
		for (const { target } of entries) {
			if (target.scrollWidth > target.clientWidth)
				target.setAttribute("tabindex", "0");
			else target.removeAttribute("tabindex");
		}
	});
	for (const box of body.querySelectorAll("pre, [data-table]"))
		observer.observe(box);
	return () => observer.disconnect();
}
