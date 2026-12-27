// SPDX-License-Identifier: AGPL-3.0-only

import { type RefObject, useEffect } from "react";

/** Loads a list's next page as `end`, after its last row, comes within about
    two screens, so that scrolling rarely reaches it. `pane` is what scrolls;
    the page's main without one. */
export function useLoadAhead(
	end: RefObject<HTMLElement | null>,
	canLoadMore: boolean,
	fetchNextPage: () => Promise<unknown>,
	pane?: RefObject<HTMLElement | null>,
) {
	useEffect(() => {
		const target = end.current;
		if (!target || !canLoadMore) return;
		const observer = new IntersectionObserver(
			([entry]) => {
				if (entry?.isIntersecting) void fetchNextPage();
			},
			{
				root: pane ? pane.current : target.closest("main"),
				rootMargin: "0px 0px 200% 0px",
			},
		);
		observer.observe(target);
		return () => observer.disconnect();
	}, [end, canLoadMore, fetchNextPage, pane]);
}
