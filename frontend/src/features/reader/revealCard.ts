// SPDX-License-Identifier: AGPL-3.0-only

import { type RefObject, useEffect, useRef, useState } from "react";

/** Scrolls `pane` so that the top of `element` sits its scroll margin below
    the pane's top (under the sticky toolbar), unless that top is in view
    already. Smoothly, or at once with reduced motion. */
function revealTop(pane: HTMLElement, element: HTMLElement) {
	const margin = Number.parseFloat(
		getComputedStyle(element).scrollMarginBlockStart,
	);
	const view = pane.getBoundingClientRect();
	const offset = element.getBoundingClientRect().top - view.top - margin;
	if (offset >= 0 && offset < view.height - margin) return;
	pane.scrollTo({
		top: pane.scrollTop + offset,
		behavior: matchMedia("(prefers-reduced-motion: reduce)").matches
			? "instant"
			: "smooth",
	});
}

/** Summarize brings the summary card into view (product §5): `request`
    asks for it, and the card is revealed once it is there, as it shows
    only when a summary starts. */
export function useRevealCard(pane: RefObject<HTMLElement | null>) {
	const card = useRef<HTMLElement>(null);
	const [asked, setAsked] = useState(0);
	const done = useRef(0);
	useEffect(() => {
		if (asked === done.current || !pane.current || !card.current) return;
		done.current = asked;
		revealTop(pane.current, card.current);
	});
	return { card, request: () => setAsked((n) => n + 1) };
}
