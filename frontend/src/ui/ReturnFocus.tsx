// SPDX-License-Identifier: AGPL-3.0-only

import {
	type ReactNode,
	type RefObject,
	useEffect,
	useLayoutEffect,
	useRef,
	useState,
} from "react";

/** Gives the focus back to what had it when an overlay opened, as soon as
    the overlay starts to close (the drawer slides out), or as it leaves the
    page (a dialog, which doesn't fade out). React Aria gives it back only a
    frame after the overlay is gone: until then the focus is on the page's
    body, where a key pressed at once, as Escape to close the phone drawer
    after Add source's Cancel, does nothing, and where the drawer may take
    the focus for itself instead of its button.
    It goes inside the overlay's Modal, around its content, so that it
    renders before anything in the overlay takes the focus. */
export function ReturnFocus({
	overlay,
	isExiting,
	children,
}: {
	/** The Modal, which the focus is given back from. */
	overlay: RefObject<HTMLElement | null>;
	/** From the Modal's render props. */
	isExiting: boolean;
	children: ReactNode;
}) {
	const [opener] = useState(() => document.activeElement);
	// After React Aria's own effects, which stop holding the focus inside
	// the overlay once it closes.
	useEffect(() => {
		if (isExiting) giveBack(opener, overlay.current);
	}, [isExiting, opener, overlay]);
	// Closed without fading out: once it has left the page, before React Aria
	// gives the focus back, and not when StrictMode only remounts it. Tried
	// after layout effects and again after passive ones, which end the
	// inertness of the page outside it. The Modal's ref is set after this
	// component's layout effects and let go before them, so it is kept here.
	const shown = useRef<HTMLElement | null>(null);
	useEffect(() => {
		shown.current = overlay.current;
		return () => giveBackOnceGone(opener, shown.current);
	}, [opener, overlay]);
	useLayoutEffect(
		() => () => giveBackOnceGone(opener, shown.current),
		[opener],
	);
	return children;
}

function giveBackOnceGone(opener: Element | null, overlay: HTMLElement | null) {
	queueMicrotask(() => {
		if (!overlay?.isConnected) giveBack(opener, null);
	});
}

function giveBack(opener: Element | null, overlay: HTMLElement | null) {
	if (
		!(opener instanceof HTMLElement) ||
		opener === document.body ||
		!opener.isConnected
	)
		return;
	const active = document.activeElement;
	// Focus moved on purpose elsewhere stays there.
	if (active !== document.body && !overlay?.contains(active)) return;
	opener.focus({ preventScroll: true });
}
