import { settled } from "./pull";
import { DOUBLE_TAP_GAP, type Step } from "./step";

/** How far apart a double-tap's two taps may land, in px. */
export const NEAR = 30;

// A finger that moves more than this, or stays down longer, isn't tapping.
const TAP_SLOP = 10;
const TAP_TIME = 300;

// What a tap on the article's text may not land on: what a tap already does
// something with, and code, which is often selected. An article's image
// counts as text: its tap waits for a second one before opening it.
const NOT_TEXT =
	'a, button, input, select, textarea, summary, label, img, video, iframe, pre, code, [role="button"], [role="toolbar"]';
const IMAGE = "button[data-image]";

/** Whether a tap on `node` may start a double-tap: on the text of the
    article in it, or on one of its images (not one in a link). */
function onText(node: EventTarget | null): boolean {
	if (!(node instanceof Element)) return false;
	const at = node.closest(IMAGE)?.parentElement ?? node;
	return at.closest("article") !== null && at.closest(NOT_TEXT) === null;
}

/** A finger going down at (x, y) at `at` (ms, an event time stamp). */
export type Touch = { x: number; y: number; at: number };

/** A tap: where the finger went down, and when it went down and up. */
export type Tap = Touch & { up: number };

/** Whether a finger down at `down` and up at `up` tapped: it hardly moved
    and didn't stay down as a long press. */
export function isTap(down: Touch, up: Touch): boolean {
	return (
		Math.hypot(up.x - down.x, up.y - down.y) <= TAP_SLOP &&
		up.at - down.at <= TAP_TIME
	);
}

/** Whether a tap `second` makes a double-tap with the tap before it. */
export function isDoubleTap(first: Tap | null, second: Touch): boolean {
	return (
		first !== null &&
		second.at - first.up <= DOUBLE_TAP_GAP &&
		Math.hypot(second.x - first.x, second.y - first.y) <= NEAR
	);
}

/** The step a double-tap at `x` opens on a pane from `left` that is `width`
    wide: Previous on its left half, Next on its right one, as the bottom
    bar orders them. */
export function stepOfTap(x: number, left: number, width: number): Step {
	return x < left + width / 2 ? "previous" : "next";
}

/** What a double-tap may open, and what to do once it does. */
export type DoubleTapTarget = {
	can: Record<Step, boolean>;
	onTap: (step: Step) => void;
	/** Says that there is no article in that direction. */
	onNone: (step: Step) => void;
};

/** Calls `onTap` when a finger double-taps the text of the article in
    `element`'s `article`: Previous on the left half, Next on the right one,
    or `onNone` when `target().can` has nothing there. The first tap must
    come on an article still for SETTLE, so that a tap that stops a fling
    (of the article or of a table in it) doesn't count, and neither may land
    on a link, a control (an article's image aside) or code, nor clear a
    selection; two fingers and a zoomed page don't count.
    The second tap's touchend is cancelled, so the browser neither clicks
    nor selects a word with it. Returns the cleanup. */
export function listenForDoubleTap(
	element: HTMLElement,
	target: () => DoubleTapTarget,
): () => void {
	let down: Touch | null = null;
	let last: Tap | null = null;
	// When the article last scrolled, as an event time stamp.
	let scrolled = Number.NEGATIVE_INFINITY;
	const onStart = (event: TouchEvent) => {
		const touch = event.touches[0];
		const zoomed = (window.visualViewport?.scale ?? 1) > 1.01;
		const selected = !(document.getSelection()?.isCollapsed ?? true);
		if (
			event.touches.length !== 1 ||
			!touch ||
			zoomed ||
			selected ||
			!onText(event.target) ||
			!settled(scrolled, event.timeStamp)
		) {
			down = null;
			last = null;
			return;
		}
		down = { x: touch.clientX, y: touch.clientY, at: event.timeStamp };
	};
	const onEnd = (event: TouchEvent) => {
		const touch = event.changedTouches[0];
		const start = down;
		down = null;
		if (!start || !touch || event.touches.length > 0) {
			last = null;
			return;
		}
		const up = { x: touch.clientX, y: touch.clientY, at: event.timeStamp };
		if (!isTap(start, up)) {
			last = null;
			return;
		}
		if (!isDoubleTap(last, start)) {
			last = { ...start, up: up.at };
			return;
		}
		last = null;
		event.preventDefault();
		const box = element.getBoundingClientRect();
		const step = stepOfTap(start.x, box.left, box.width);
		const { can, onTap, onNone } = target();
		if (can[step]) onTap(step);
		else onNone(step);
	};
	const onCancel = () => {
		down = null;
		last = null;
	};
	const onScroll = (event: Event) => {
		scrolled = event.timeStamp;
		onCancel();
	};
	// Captured, so that a table scrolling sideways in the article counts.
	element.addEventListener("scroll", onScroll, {
		capture: true,
		passive: true,
	});
	element.addEventListener("touchstart", onStart, { passive: true });
	element.addEventListener("touchend", onEnd);
	element.addEventListener("touchcancel", onCancel);
	return () => {
		element.removeEventListener("scroll", onScroll, { capture: true });
		element.removeEventListener("touchstart", onStart);
		element.removeEventListener("touchend", onEnd);
		element.removeEventListener("touchcancel", onCancel);
	};
}
