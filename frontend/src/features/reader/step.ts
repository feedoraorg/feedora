import { type ListRoute, navigate } from "../../app/router";

/** Previous or Next. */
export type Step = "previous" | "next";

/** The longest a double-tap's second tap may follow its first, in ms, from
    the first finger lifting to the second going down (doubleTap.ts). A tap
    on an article's image waits this long before opening it (ReaderPane). */
export const DOUBLE_TAP_GAP = 300;

// The article Previous or Next opened last, until it has loaded.
let pending: { id: number; step: Step; focus: boolean } | null = null;

/** Opens article `id` in place of the open one, as Previous or Next: Back
    still closes the reader. Once it loads, its title is announced and, after
    a press (`focus`), the phone's bar focuses the same control again. */
export function openStep(
	route: ListRoute,
	id: number,
	step: Step,
	{ focus }: { focus: boolean },
) {
	pending = { id, step, focus };
	navigate({ ...route, itemId: id }, { replace: true });
}

/** How article `id` was opened: by Previous or Next, or null. */
export function stepOf(id: number): Step | null {
	return pending?.id === id ? pending.step : null;
}

/** The control to focus as article `id` shows: the one pressed to open it,
    or the other one when the end of the list leaves it disabled. */
export function stepFocus(id: number, can: Record<Step, boolean>): Step | null {
	if (pending?.id !== id || !pending.focus) return null;
	const other = pending.step === "next" ? "previous" : "next";
	if (can[pending.step]) return pending.step;
	return can[other] ? other : null;
}

/** Forgets how article `id` was opened, once it has loaded. */
export function forgetStep(id: number) {
	if (pending?.id === id) pending = null;
}
