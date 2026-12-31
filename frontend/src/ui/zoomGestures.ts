// SPDX-License-Identifier: AGPL-3.0-only

import { FITTED, type Point, type View, within, zoomAt } from "./zoom";

// Finger travel under which a touch is a tap, and a double-tap's limits.
const SLOP = 10;
const DOUBLE_TAP_MS = 300;
const DOUBLE_TAP_PX = 30;
const DOUBLE_TAP_SCALE = 2;
// How far an arrow key pans, as a part of the screen.
const KEY_STEP = 1 / 4;
const ARROWS: Record<string, Point> = {
	ArrowLeft: { x: 1, y: 0 },
	ArrowRight: { x: -1, y: 0 },
	ArrowUp: { x: 0, y: 1 },
	ArrowDown: { x: 0, y: -1 },
};

/** Zooms and pans the image inside `overlay` by setting its transform, so
    that the browser never zooms the page there (the overlay sets
    `touch-action: none`). `gestured` tells whether the current or last press
    moved or zoomed. Returns what zooms it around the screen's center, for the
    buttons, and what stops it all. */
export function attachZoom(
	overlay: HTMLElement,
	gestured: { current: boolean },
) {
	let view = FITTED;
	const pointers = new Map<number, Point>();
	// The view, pointers and fitted box when the current drag or pinch began.
	let start: { view: View; points: Point[]; box: DOMRect } | null = null;
	let lastTap: (Point & { time: number }) | null = null;
	// A tap on the zoomed image, until it can't be a double-tap's first.
	let centering: ReturnType<typeof setTimeout> | undefined;

	const image = () => overlay.querySelector("img");
	// The image's box at its fitted size, from its transformed one.
	const fittedBox = (img: HTMLImageElement) => {
		const rect = img.getBoundingClientRect();
		return new DOMRect(
			rect.x - view.x,
			rect.y - view.y,
			rect.width / view.scale,
			rect.height / view.scale,
		);
	};
	const show = (next: View, box: DOMRect) => {
		const img = image();
		if (!img) return;
		view = within(next, box, {
			width: innerWidth,
			height: innerHeight,
		});
		img.style.transform =
			view.scale === 1
				? ""
				: `translate(${view.x}px, ${view.y}px) scale(${view.scale})`;
	};
	const panBy = (dx: number, dy: number) => {
		const img = image();
		if (img) show({ ...view, x: view.x + dx, y: view.y + dy }, fittedBox(img));
	};
	const zoomBy = (factor: number) => {
		const img = image();
		if (!img) return;
		const box = fittedBox(img);
		const center = { x: innerWidth / 2, y: innerHeight / 2 };
		show(zoomAt(view, factor, relative(center, box)), box);
	};
	// Moves the point under a tap or a click to the screen's center: panning
	// without a drag.
	const center = ({ x, y }: Point) =>
		panBy(innerWidth / 2 - x, innerHeight / 2 - y);
	const begin = () => {
		const img = image();
		start = img
			? { view, points: [...pointers.values()], box: fittedBox(img) }
			: null;
	};
	const relative = (point: Point, box: DOMRect) => ({
		x: point.x - box.x,
		y: point.y - box.y,
	});
	const pair = ([a, b, ...rest]: Point[]): [Point, Point] | null =>
		a && b && rest.length === 0 ? [a, b] : null;
	const middle = ([a, b]: [Point, Point]) => ({
		x: (a.x + b.x) / 2,
		y: (a.y + b.y) / 2,
	});
	const distance = ([a, b]: [Point, Point]) => Math.hypot(a.x - b.x, a.y - b.y);

	const onPointerDown = (event: PointerEvent) => {
		if (event.pointerType === "mouse" && event.button !== 0) return;
		if (pointers.size === 0) gestured.current = false;
		clearTimeout(centering);
		pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
		if (pointers.size > 2) return;
		if (pointers.size === 2) gestured.current = true;
		begin();
	};
	const onPointerMove = (event: PointerEvent) => {
		if (!pointers.has(event.pointerId) || !start) return;
		// A mouse released outside the window sends no pointerup.
		if (event.pointerType === "mouse" && event.buttons === 0)
			return onPointerUp(event);
		pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
		const points = [...pointers.values()];
		const { box } = start;
		const now = pair(points);
		const then = pair(start.points);
		if (now && then && distance(then) > 0) {
			show(
				zoomAt(
					start.view,
					distance(now) / distance(then),
					relative(middle(then), box),
					relative(middle(now), box),
				),
				box,
			);
			return;
		}
		const [finger] = points;
		const [from] = start.points;
		if (!finger || !from || points.length > 1 || start.points.length > 1)
			return;
		const dx = finger.x - from.x;
		const dy = finger.y - from.y;
		if (!gestured.current && Math.hypot(dx, dy) < SLOP) return;
		gestured.current = true;
		if (start.view.scale === 1) return;
		show({ ...start.view, x: start.view.x + dx, y: start.view.y + dy }, box);
	};
	const onPointerUp = (event: PointerEvent) => {
		if (!pointers.delete(event.pointerId)) return;
		// The fingers left on the screen go on from where they are.
		if (pointers.size === 1 || pointers.size === 2) begin();
		if (pointers.size > 0) return;
		start = null;
		const img = image();
		if (
			event.type !== "pointerup" ||
			gestured.current ||
			!img ||
			event.target !== img
		) {
			lastTap = null;
			return;
		}
		if (event.pointerType !== "touch")
			return center({ x: event.clientX, y: event.clientY });
		const tap = { x: event.clientX, y: event.clientY, time: event.timeStamp };
		if (
			lastTap &&
			tap.time - lastTap.time < DOUBLE_TAP_MS &&
			Math.hypot(tap.x - lastTap.x, tap.y - lastTap.y) < DOUBLE_TAP_PX
		) {
			const box = fittedBox(img);
			show(
				view.scale > 1
					? FITTED
					: zoomAt(view, DOUBLE_TAP_SCALE, relative(tap, box)),
				box,
			);
			lastTap = null;
			return;
		}
		lastTap = tap;
		centering = setTimeout(() => center(tap), DOUBLE_TAP_MS);
	};
	// What a trackpad pinch sends, as Ctrl + wheel does.
	const onWheel = (event: WheelEvent) => {
		const img = image();
		if (!event.ctrlKey || !img) return;
		event.preventDefault();
		const box = fittedBox(img);
		const at = relative({ x: event.clientX, y: event.clientY }, box);
		// Firefox counts a mouse wheel's steps in lines.
		const delta = event.deltaY * (event.deltaMode === 1 ? 16 : 1);
		show(zoomAt(view, Math.exp(-delta / 100), at), box);
	};

	const onKeyDown = (event: KeyboardEvent) => {
		const arrow = ARROWS[event.key];
		if (!arrow || view.scale === 1) return;
		if (event.ctrlKey || event.altKey || event.metaKey) return;
		event.preventDefault();
		panBy(arrow.x * innerWidth * KEY_STEP, arrow.y * innerHeight * KEY_STEP);
	};

	// In the capture phase on the window, before React Aria's listener for a
	// press beside the image (on the document) can stop the event.
	const inside =
		(listener: (event: PointerEvent) => void) => (event: PointerEvent) => {
			if (event.target instanceof Node && overlay.contains(event.target))
				listener(event);
		};
	const listeners = {
		pointerdown: inside(onPointerDown),
		pointermove: onPointerMove,
		pointerup: onPointerUp,
		pointercancel: onPointerUp,
	};
	for (const [type, listener] of Object.entries(listeners))
		addEventListener(type as keyof typeof listeners, listener, true);
	overlay.addEventListener("wheel", onWheel, { passive: false });
	overlay.addEventListener("keydown", onKeyDown);
	const detach = () => {
		clearTimeout(centering);
		for (const [type, listener] of Object.entries(listeners))
			removeEventListener(type as keyof typeof listeners, listener, true);
		overlay.removeEventListener("wheel", onWheel);
		overlay.removeEventListener("keydown", onKeyDown);
	};
	return { zoomBy, detach };
}
