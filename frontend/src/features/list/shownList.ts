// SPDX-License-Identifier: AGPL-3.0-only

import { useSyncExternalStore } from "react";

/** An article of the shown list, as Previous and Next need it. */
export type ListedArticle = { id: number; title: string };

/** The list or search results shown beside the reader (hidden behind it on
    the phone): their loaded articles in order, and how to load more, null
    while the next page can't load. */
export type ShownList = {
	articles: readonly ListedArticle[];
	loadMore: (() => void) | null;
};

let shown: ShownList | null = null;
const listeners = new Set<() => void>();

/** Sets the shown list, or null when no list is shown. */
export function showList(list: ShownList | null) {
	shown = list;
	for (const listener of listeners) listener();
}

function subscribe(listener: () => void) {
	listeners.add(listener);
	return () => listeners.delete(listener);
}

/** The shown list, for the reader's Previous and Next. */
export function useShownList(): ShownList | null {
	return useSyncExternalStore(subscribe, () => shown);
}
