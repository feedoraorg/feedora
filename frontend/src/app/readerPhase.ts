// SPDX-License-Identifier: AGPL-3.0-only

import { type RefObject, useEffect, useState } from "react";

/** Where the reader is in its slide (product §5, Layout): `opening` and
    `closing` while the panes' columns change, so that a closing reader
    keeps showing what it had until it is gone, and its content keeps its
    width meanwhile (Shell.module.css). */
export type ReaderPhase = "opening" | "open" | "closing" | "closed";

// After the slide, in case its transitionend never comes (one pane, where
// nothing slides, or reduced motion, where the duration is 0).
const SPARE_MS = 50;

function slideMs(): number {
	const value = getComputedStyle(document.documentElement)
		.getPropertyValue("--duration-slide")
		.trim();
	const ms = Number.parseFloat(value);
	if (Number.isNaN(ms)) return 0;
	return value.endsWith("ms") ? ms : ms * 1000;
}

// The width of a scrollbar where the system draws one beside the content
// (0 where scrollbars overlay it), measured once.
let scrollbar: number | undefined;

function scrollbarWidth(): number {
	if (scrollbar === undefined) {
		const probe = document.createElement("div");
		probe.style.cssText =
			"position: absolute; inline-size: 100px; overflow: scroll; visibility: hidden";
		document.body.append(probe);
		scrollbar = probe.offsetWidth - probe.clientWidth;
		probe.remove();
	}
	return scrollbar;
}

/** The reader's phase as `isOpen` changes, `panes` being the grid whose
    columns slide. Another item opened in an open reader changes nothing. */
export function useReaderPhase(
	isOpen: boolean,
	panes: RefObject<HTMLElement | null>,
): ReaderPhase {
	const [phase, setPhase] = useState<ReaderPhase>(isOpen ? "open" : "closed");
	const [wasOpen, setWasOpen] = useState(isOpen);
	if (wasOpen !== isOpen) {
		setWasOpen(isOpen);
		setPhase(isOpen ? "opening" : "closing");
	}
	// Each change of phase restarts the wait: a slide turned back halfway gets
	// its whole time.
	useEffect(() => {
		if (phase !== "opening" && phase !== "closing") return;
		const settle = () =>
			setPhase((now) =>
				now === "opening" ? "open" : now === "closing" ? "closed" : now,
			);
		const element = panes.current;
		element?.style.setProperty("--scrollbar", `${scrollbarWidth()}px`);
		const onEnd = (event: TransitionEvent) => {
			if (
				event.target === element &&
				event.propertyName === "grid-template-columns"
			)
				settle();
		};
		element?.addEventListener("transitionend", onEnd);
		const timer = setTimeout(settle, slideMs() + SPARE_MS);
		return () => {
			element?.removeEventListener("transitionend", onEnd);
			clearTimeout(timer);
		};
	}, [phase, panes]);
	return phase;
}

/** What a reader shows: the open item (an id, or the route it opened
    with), else while it closes the one it showed last. `key` tells two
    values apart, for values made anew at each render. */
export function useKept<T>(
	value: T | null,
	phase: ReaderPhase,
	key: (value: T) => unknown = (value) => value,
): T | null {
	const [kept, setKept] = useState(value);
	if (value !== null && (kept === null || key(value) !== key(kept)))
		setKept(value);
	return value ?? (phase === "closing" ? kept : null);
}
