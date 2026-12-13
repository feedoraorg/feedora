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
