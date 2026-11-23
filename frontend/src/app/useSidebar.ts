import { useCallback, useRef, useState } from "react";
import { useStoredChoice } from "../features/list/filter";
import { useMediaQuery } from "../lib/media";
import { useShortcut } from "../lib/shortcuts";

/** The width from which the sidebar is a pane rather than a drawer; the same
    breakpoint as Shell.module.css. */
const WIDE = "(width >= 1200px)";
const KEY = "feedora.sidebar";

function stored(): boolean {
	try {
		return localStorage.getItem(KEY) !== null;
	} catch {
		return false;
	}
}

/** The sidebar's state: from 1200 px a pane that `b` and the header's button
    collapse, remembered on the device, below a drawer that they open. The drawer closes when `url`
    changes, Back and Forward included. */
export function useSidebar(url: string) {
	const isWide = useMediaQuery(WIDE);
	const [isCollapsed, setCollapsed] = useStoredChoice(KEY, "hidden", stored);
	const [isDrawerOpen, setDrawerOpen] = useState(false);
	// Whether the drawer was opened for its search box.
	const [isDrawerSearch, setDrawerSearch] = useState(false);
	const [shownUrl, setShownUrl] = useState(url);
	/** The pane, and the header holding the button that toggles it. */
	const paneRef = useRef<HTMLDivElement>(null);
	const headerRef = useRef<HTMLElement>(null);

	// The drawer closes past the breakpoint and on another page.
	if (isDrawerOpen && (isWide || url !== shownUrl)) setDrawerOpen(false);
	if (url !== shownUrl) setShownUrl(url);
	if (isDrawerSearch && !isDrawerOpen) setDrawerSearch(false);

	const toggle = useCallback(() => {
		if (!matchMedia(WIDE).matches) {
			setDrawerOpen((open) => !open);
			return;
		}
		// Focus inside a collapsing pane would fall back to the page.
		if (paneRef.current?.contains(document.activeElement)) {
			headerRef.current?.querySelector("button")?.focus();
		}
		setCollapsed(!isCollapsed);
	}, [isCollapsed, setCollapsed]);

	useShortcut("sidebar", toggle);

	/** Shows the sidebar if it's hidden, and puts focus in its search box. */
	const focusSearch = useCallback(() => {
		if (!matchMedia(WIDE).matches) {
			// The drawer renders as a transition, so its search box takes the
			// focus itself once it appears.
			setDrawerOpen(true);
			setDrawerSearch(true);
			return;
		}
		setCollapsed(false);
		// Once shown.
		requestAnimationFrame(() =>
			document
				.querySelector<HTMLInputElement>('nav input[type="search"]')
				?.focus(),
		);
	}, [setCollapsed]);
	useShortcut("search", focusSearch);

	return {
		/** Whether the sidebar shows as a pane, which the layout sizes. */
		isPane: isWide && !isCollapsed,
		isCollapsed: isWide && isCollapsed,
		isDrawerOpen,
		isDrawerSearch,
		isShown: isWide ? !isCollapsed : isDrawerOpen,
		setDrawerOpen,
		toggle,
		paneRef,
		headerRef,
	};
}
