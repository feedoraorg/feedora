// SPDX-License-Identifier: AGPL-3.0-only

// Mark all as read without Feedora: over the articles this device keeps, each a
// change of its own. Loaded on demand.

import type { ListView } from "../../app/boot";
import type { MarkedRead } from "../../lib/apiTypes";
import { keptUnread } from "./answers";
import { keepChanges, sendChanges } from "./changes";

type Article = { id: number; first_seen_at: string };

/** What was marked, with the articles themselves for its Undo. */
export type KeptMarking = MarkedRead & { kept: Article[] };

/** The articles of the view it would mark; undefined when only Feedora knows. */
export const unreadIn = (view: ListView): Promise<Article[] | undefined> =>
	keptUnread(view.view, "id" in view ? view.id : null);

export async function markKept(kept: Article[]): Promise<KeptMarking> {
	await keepChanges(kept, { state: { read: true, read_via: "bulk" } });
	return {
		ids: kept.map(({ id }) => id),
		read_at: new Date().toISOString(),
		kept,
	};
}

export async function unmarkKept({ ids, kept }: KeptMarking) {
	await keepChanges(kept, { state: { read: false } });
	void sendChanges();
	return { ids };
}
