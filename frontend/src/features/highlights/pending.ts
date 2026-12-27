// SPDX-License-Identifier: AGPL-3.0-only

// Highlight changes on their way to the server. Kept apart from the rest of
// highlights, which loads lazily, for the reader's query to check.

// Articles with a highlight change on its way to the server, by count.
const pending = new Map<number, number>();

/** Whether a highlight change to the article is on its way to the server:
    an answer loaded meanwhile may predate it, so the reader keeps its copy. */
export function isChangingHighlights(itemId: number): boolean {
	return (pending.get(itemId) ?? 0) > 0;
}

export async function sending<T>(
	itemId: number,
	send: () => Promise<T>,
): Promise<T> {
	pending.set(itemId, (pending.get(itemId) ?? 0) + 1);
	try {
		return await send();
	} finally {
		const left = (pending.get(itemId) ?? 1) - 1;
		if (left > 0) pending.set(itemId, left);
		else pending.delete(itemId);
	}
}
