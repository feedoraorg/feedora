// SPDX-License-Identifier: AGPL-3.0-only

import { navigate, parseRoute } from "../../app/router";
import type { Order } from "../../lib/apiTypes";
import { ITEMS_KEY } from "../list/items";

/** How far back the results go, by the date their rows show. */
export type DateRange = "any" | "day" | "week" | "month" | "year";

export const DATE_RANGES: readonly DateRange[] = [
	"any",
	"day",
	"week",
	"month",
	"year",
];

const DAYS: Record<Exclude<DateRange, "any">, number> = {
	day: 1,
	week: 7,
	month: 30,
	year: 365,
};

/** The search view's choices besides the words. */
export type SearchFilters = {
	order: Order;
	/** Only this source's articles, or every source's. */
	source: number | null;
	starred: boolean;
	date: DateRange;
};

export const NO_FILTERS: SearchFilters = {
	order: "relevance",
	source: null,
	starred: false,
	date: "any",
};

/** The longest query the API takes, in characters. */
export const MAX_QUERY = 500;

/** The longest name of a saved search, in characters. */
export const MAX_NAME = 100;

/** Whether `q` has something to search: words of letters or digits. Other
    characters are ignored, so they alone would find nothing. */
export function isSearchable(q: string): boolean {
	return /[\p{L}\p{N}]/u.test(q);
}

/** The query key of a search's results. It is a list's, so that reading or
    starring an article patches its row here too. */
export function searchKey(q: string, filters: SearchFilters) {
	return [...ITEMS_KEY, "search", q, filters] as const;
}

/** The API query of a search's first page; the date range ends at `now`.
    A longer query, as from an edited URL, is cut rather than refused. */
export function searchQuery(q: string, filters: SearchFilters, now: number) {
	const { order, source, starred, date } = filters;
	return {
		// 500 UTF-16 units are at most 500 characters.
		q: q.slice(0, MAX_QUERY),
		order: order === "relevance" ? undefined : order,
		source: source ?? undefined,
		starred: starred || undefined,
		since:
			date === "any"
				? undefined
				: new Date(now - DAYS[date] * 86_400_000).toISOString(),
	};
}

/** Opens the search view for `q`. A new query of the search view takes its
    place, so that Back leaves the search. */
export function openSearch(q: string) {
	const isOpen = parseRoute(location.href).view === "search";
	navigate({ view: "search", q, itemId: null }, { replace: isOpen });
}
