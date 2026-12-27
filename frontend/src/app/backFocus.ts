// SPDX-License-Identifier: AGPL-3.0-only

import { type RefObject, useEffect, useRef } from "react";

/** Back to a list puts the focus on the link of what was just closed, `open`
    until then, unless the focus went somewhere on purpose: it may be
    somewhere still in sight (a dialog, the sidebar). The reader and, on a
    phone or where the reader shows alone, the list hid it, so it fell to the
    page. `linkOf` gives the link's selector within `list`. */
export function useBackFocus(
	open: number | null,
	list: RefObject<HTMLElement | null>,
	linkOf: (id: number) => string,
) {
	const closing = useRef(open);
	const selector = useRef(linkOf);
	selector.current = linkOf;
	useEffect(() => {
		const closed = closing.current;
		closing.current = open;
		if (open !== null || closed === null) return;
		const active = document.activeElement;
		const isLost =
			!active ||
			active === document.body ||
			!active.checkVisibility() ||
			active.closest("[data-pane=reader]") !== null;
		if (!isLost) return;
		list.current
			?.querySelector<HTMLElement>(selector.current(closed))
			?.focus({ preventScroll: true });
	}, [open, list]);
}
