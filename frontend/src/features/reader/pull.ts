import type { Step } from "./step";

/** How far a finger pulls past the article's edge before letting go opens
    the previous or next article: about a third of a phone's screen, as the
    browser's pull-to-refresh, so that a swipe that reads on doesn't. */
export const PULL = 160;

/** How long the article must have been still at its edge as the touch
    began, in ms: a swipe that follows the one that reached the end, or that
    stops a fling there, scrolls on and doesn't pull. */
export const SETTLE = 300;

// The indicator follows the finger at half its speed, as pull-to-refresh's,
// and stops a little past the point where letting go opens.
const FOLLOW = 0.5;
const FOLLOW_MAX = PULL * 1.25;

// Scrolling back by less than this, as a finger's jitter, keeps the pull.
const SCROLL_SLOP = 8;

// How far a touch moves before it counts as sideways or as up and down.
const AXIS_SLOP = 10;

/** Whether the article was at its top and at its end as the touch began. */
export type Edges = { atTop: boolean; atEnd: boolean };

/** What a touch that moved by `dy` (positive: down) while the article
    scrolled by `scrolled` pulls toward, and how far: pulling up at the end
    is Next, pulling down at the top Previous. Null when it isn't a pull,
    such as when the article scrolled away from its edge. */
export function pullOf(
	edges: Edges,
	dy: number,
	scrolled: number,
): { step: Step; distance: number } | null {
	if (dy < 0 && edges.atEnd && scrolled >= -SCROLL_SLOP) {
		return { step: "next", distance: -dy };
	}
	if (dy > 0 && edges.atTop && scrolled <= SCROLL_SLOP) {
		return { step: "previous", distance: dy };
	}
	return null;
}

/** Whether a touch at `at` began on an article last scrolled at
    `scrolled` (both in ms, as event time stamps), so it may pull. */
export function settled(scrolled: number, at: number): boolean {
	return at - scrolled >= SETTLE;
}

/** How far the indicator has moved in, in px, for a pull of `distance`. */
export function followOf(distance: number): number {
	return Math.min(distance, FOLLOW_MAX) * FOLLOW;
}

/** What a pull may open, and what to do once it does. */
export type PullTarget = {
	can: Record<Step, boolean>;
	onPull: (step: Step) => void;
};

/** Calls `onPull` when a finger pulls the article in `element` past its end
    or its top by PULL and lets go, toward a step `can` allows; `target()`
    gives both as they are at that moment. The pull counts only when the
    article was already at that edge, and still for SETTLE, as the touch
    began, so a fling that runs into the end just stops there. Two fingers,
    a zoomed page and touches on a toolbar don't pull. Returns the cleanup.

    `hint` shows the pull through its attributes, for its CSS: `data-pull`
    (the step), `--pull` (0 to 1, how far), `--pull-offset` (how far it
    has followed the finger), `data-reached` (past PULL) and `data-armed`
    (past PULL toward a step there is: let go now, it opens). Pulling back
    under PULL before letting go cancels. */
export function listenForPull(
	element: HTMLElement,
	hint: () => HTMLElement | null,
	target: () => PullTarget,
): () => void {
	let start: { x: number; y: number; top: number; edges: Edges } | null = null;
	let axis: "x" | "y" | null = null;
	let pull: ReturnType<typeof pullOf> = null;
	// When the article last scrolled, as an event time stamp.
	let scrolled = Number.NEGATIVE_INFINITY;
	const armed = (p: typeof pull) =>
		p !== null && p.distance >= PULL && target().can[p.step];
	const show = () => {
		const shown = hint();
		if (!shown) return;
		if (pull === null) {
			shown.removeAttribute("data-pull");
			shown.removeAttribute("data-reached");
			shown.removeAttribute("data-armed");
			return;
		}
		shown.dataset.pull = pull.step;
		shown.style.setProperty("--pull", `${Math.min(pull.distance / PULL, 1)}`);
		shown.style.setProperty("--pull-offset", `${followOf(pull.distance)}px`);
		shown.toggleAttribute("data-reached", pull.distance >= PULL);
		shown.toggleAttribute("data-armed", armed(pull));
	};
	const reset = () => {
		start = null;
		pull = null;
		show();
	};
	const onStart = (event: TouchEvent) => {
		const touch = event.touches[0];
		const onToolbar =
			event.target instanceof Element &&
			event.target.closest('[role="toolbar"]') !== null;
		const zoomed = (window.visualViewport?.scale ?? 1) > 1.01;
		if (event.touches.length !== 1 || !touch || onToolbar || zoomed) {
			reset();
			return;
		}
		const top = element.scrollTop;
		const edges = {
			atTop: top <= 0,
			atEnd: top + element.clientHeight >= element.scrollHeight - 1,
		};
		axis = null;
		pull = null;
		start =
			(edges.atTop || edges.atEnd) && settled(scrolled, event.timeStamp)
				? { x: touch.clientX, y: touch.clientY, top, edges }
				: null;
	};
	const onMove = (event: TouchEvent) => {
		const touch = event.touches[0];
		if (!start) return;
		if (event.touches.length !== 1 || !touch) {
			reset();
			return;
		}
		const dy = touch.clientY - start.y;
		const dx = touch.clientX - start.x;
		if (axis === null && Math.hypot(dx, dy) >= AXIS_SLOP) {
			axis = Math.abs(dx) > Math.abs(dy) ? "x" : "y";
		}
		if (axis === "x") {
			reset();
			return;
		}
		if (axis !== "y") return;
		pull = pullOf(start.edges, dy, element.scrollTop - start.top);
		show();
	};
	const onEnd = () => {
		const done = armed(pull) ? pull?.step : undefined;
		reset();
		if (done) target().onPull(done);
	};
	const onScroll = (event: Event) => {
		scrolled = event.timeStamp;
	};
	element.addEventListener("scroll", onScroll, { passive: true });
	element.addEventListener("touchstart", onStart, { passive: true });
	element.addEventListener("touchmove", onMove, { passive: true });
	element.addEventListener("touchend", onEnd);
	element.addEventListener("touchcancel", reset);
	return () => {
		element.removeEventListener("scroll", onScroll);
		element.removeEventListener("touchstart", onStart);
		element.removeEventListener("touchmove", onMove);
		element.removeEventListener("touchend", onEnd);
		element.removeEventListener("touchcancel", reset);
	};
}
