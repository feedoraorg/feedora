// SPDX-License-Identifier: AGPL-3.0-only

// What the reader's toolbar needs from highlights, kept apart from the
// rest, which loads lazily (HighlightLayer).

/** Whether the browser can paint highlights (the CSS Custom Highlight API). */
export function canHighlight(): boolean {
	return typeof CSS !== "undefined" && "highlights" in CSS;
}

const listeners = new Set<(itemId: number) => void>();
// Asked for before the layer that shows it had loaded.
let asked: number | null = null;

/** Opens the list of the article's highlights (⋯ › Highlights). */
export function showHighlightList(itemId: number): void {
	asked = listeners.size === 0 ? itemId : null;
	for (const listener of listeners) listener(itemId);
}

/** Calls `listener` when the list of an article's highlights is asked for,
    at once if it was asked for before. */
export function onHighlightList(
	listener: (itemId: number) => void,
): () => void {
	listeners.add(listener);
	if (asked !== null) listener(asked);
	asked = null;
	return () => listeners.delete(listener);
}

const goers = new Set<(itemId: number, id: number) => void>();
// Asked for before the article's layer was there: kept for it.
let goingTo: { itemId: number; id: number } | null = null;

/** Scrolls the article to highlight `id`, once it shows (Highlights view). */
export function goToHighlight(itemId: number, id: number): void {
	goingTo = { itemId, id };
	for (const goer of goers) goer(itemId, id);
}

/** Calls `goer` for each highlight to scroll to, at once for one asked for
    just before; it returns whether it took it. One asked for before is
    dropped when another article's layer comes instead. */
export function onGoToHighlight(
	goer: (itemId: number, id: number) => boolean,
): () => void {
	const take = (itemId: number, id: number) => {
		if (goer(itemId, id)) goingTo = null;
	};
	goers.add(take);
	const pending = goingTo;
	goingTo = null;
	if (pending) goer(pending.itemId, pending.id);
	return () => goers.delete(take);
}
