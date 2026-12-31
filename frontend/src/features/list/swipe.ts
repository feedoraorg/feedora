// SPDX-License-Identifier: AGPL-3.0-only

import { useQueryClient } from "@tanstack/react-query";
import { type RefObject, useCallback, useEffect, useRef } from "react";
import { t } from "../../lib/i18n";
import { PHONE } from "../../lib/media";
import { showToast } from "../../ui/toasts";
import { knownState, useChangeState } from "./state";

/** What a list row swiped on a touch screen does: right toggles read, left
    toggles the star (product.md §5). */
export type SwipeAction = "read" | "star";

/** How far a touch moves before it counts as a swipe or as a scroll. */
export const SLOP = 10;

/** How long after a swipe a click on its row is the swipe's own. React Aria
    clicks a link itself 80 ms after a touch ends without one, for long
    presses; the next touch may have started by then. */
const CLICK_AFTER = 500;

/** Whether a touch that moved by `dx`, `dy` is a sideways swipe ("x"), a
    scroll ("y"), or not yet either (null). */
export function swipeAxis(dx: number, dy: number): "x" | "y" | null {
	if (Math.hypot(dx, dy) < SLOP) return null;
	return Math.abs(dx) > Math.abs(dy) ? "x" : "y";
}

/** The action of a row `width` wide, released after following the touch
    by `dx`: past a third of the row, at most 120 px, it acts. */
export function swipeAction(dx: number, width: number): SwipeAction | null {
	const distance = Math.min(width / 3, 120);
	if (dx >= distance) return "read";
	if (dx <= -distance) return "star";
	return null;
}

/** Whether the page is zoomed in: a finger then moves the page, and the
    rows leave it to the browser (ItemList.module.css). */
const isZoomed = () => (globalThis.visualViewport?.scale ?? 1) > 1.01;

globalThis.visualViewport?.addEventListener("resize", () => {
	document.documentElement.toggleAttribute("data-zoomed", isZoomed());
});

/** Makes `row` follow a touch that moves sideways first, and calls `onSwipe`
    when it is released far enough, in the phone layout. The browser keeps
    vertical scrolling and zooming (the row's `touch-action`); a second
    finger, on any row, ends the swipe, and a mouse or pen never swipes.

    The row shows the gesture through its attributes, for its CSS:
    `--swipe-x` (the offset), `data-swipe` (the action of that direction),
    `data-armed` (released now, it acts) and `data-dragging` (no transition
    while the touch moves). The tap that ends a swipe doesn't open the row. */
export function useSwipe(
	row: RefObject<HTMLElement | null>,
	onSwipe: ((action: SwipeAction) => void) | undefined,
) {
	const latest = useRef(onSwipe);
	useEffect(() => {
		latest.current = onSwipe;
	});
	const enabled = onSwipe !== undefined;
	useEffect(() => {
		const element = row.current;
		if (!element || !enabled) return;
		let start: { id: number; x: number; y: number; width: number } | null =
			null;
		let axis: "x" | "y" | null = null;
		let swipedAt = Number.NEGATIVE_INFINITY;
		const dx = (event: PointerEvent) => event.clientX - (start?.x ?? 0);
		const show = (offset: number) => {
			element.style.setProperty("--swipe-x", `${offset}px`);
			if (offset !== 0) element.dataset.swipe = offset > 0 ? "read" : "star";
			const armed = start && swipeAction(offset, start.width) !== null;
			element.toggleAttribute("data-armed", Boolean(armed));
		};
		const end = () => {
			start = null;
			axis = null;
			document.removeEventListener("pointerdown", onSecond, true);
			element.removeAttribute("data-dragging");
			// Slides back; data-swipe stays, so the color stays under it.
			show(0);
		};
		// Another finger: a pinch, which moves the first one sideways too.
		const onSecond = (event: PointerEvent) => {
			if (event.pointerId !== start?.id) end();
		};
		const onDown = (event: PointerEvent) => {
			if (event.pointerType !== "touch" || !event.isPrimary) return;
			// Swipes are for the phone layout, where a row spans the screen.
			if (!matchMedia(PHONE).matches || isZoomed()) return;
			const { clientX: x, clientY: y, pointerId: id } = event;
			start = { id, x, y, width: element.offsetWidth };
			axis = null;
			document.addEventListener("pointerdown", onSecond, true);
		};
		const onMove = (event: PointerEvent) => {
			if (!start || event.pointerId !== start.id) return;
			if (axis === null) {
				axis = swipeAxis(dx(event), event.clientY - start.y);
				if (axis === "x") element.setAttribute("data-dragging", "");
			}
			if (axis === "x") show(dx(event));
		};
		const onUp = (event: PointerEvent) => {
			if (!start || event.pointerId !== start.id) return;
			const action = axis === "x" ? swipeAction(dx(event), start.width) : null;
			if (axis === "x") swipedAt = event.timeStamp;
			end();
			if (action) latest.current?.(action);
		};
		// The browser took the touch over, to scroll.
		const onCancel = (event: PointerEvent) => {
			if (start && event.pointerId === start.id) end();
		};
		const onClick = (event: MouseEvent) => {
			if (event.timeStamp - swipedAt > CLICK_AFTER) return;
			event.preventDefault();
			event.stopPropagation();
		};
		element.addEventListener("pointerdown", onDown);
		element.addEventListener("pointermove", onMove);
		element.addEventListener("pointerup", onUp);
		element.addEventListener("pointercancel", onCancel);
		element.addEventListener("click", onClick, { capture: true });
		return () => {
			document.removeEventListener("pointerdown", onSecond, true);
			element.removeEventListener("pointerdown", onDown);
			element.removeEventListener("pointermove", onMove);
			element.removeEventListener("pointerup", onUp);
			element.removeEventListener("pointercancel", onCancel);
			element.removeEventListener("click", onClick, { capture: true });
		};
	}, [row, enabled]);
}

/** What a swiped row does: toggles read or the star, with an Undo toast,
    since a swipe is easy to make by accident. */
export function useSwipeActions() {
	const queryClient = useQueryClient();
	const changeState = useChangeState();
	return useCallback(
		(id: number, action: SwipeAction) => {
			const state = knownState(queryClient, id);
			if (!state) return;
			if (action === "read") {
				changeState(id, { read: !state.read });
				showToast(t(state.read ? "list.swipe.unread" : "list.swipe.read"), {
					onUndo: () => changeState(id, { read: state.read }),
				});
			} else {
				changeState(id, { starred: !state.starred });
				showToast(
					t(state.starred ? "list.swipe.unstarred" : "list.swipe.starred"),
					{ onUndo: () => changeState(id, { starred: state.starred }) },
				);
			}
		},
		[queryClient, changeState],
	);
}
