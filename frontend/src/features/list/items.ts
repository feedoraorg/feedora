// SPDX-License-Identifier: AGPL-3.0-only

import type { InfiniteData, QueryClient } from "@tanstack/react-query";
import {
	filterKey,
	isMarkView,
	type ListChoice,
	type ListView,
} from "../../app/boot";
import type { ListRoute } from "../../app/router";
import type { Counts, Item, ItemPage, Status } from "../../lib/apiTypes";

export const ITEMS_KEY = ["items"] as const;

/** The query key of every article the reader has loaded. */
export const ITEM_KEY = ["item"] as const;

/** The query key of one article, as the reader shows it. */
export function itemKey(id: number) {
	return [...ITEM_KEY, id] as const;
}

export type ItemPatch = Partial<
	Pick<Item, "read" | "starred" | "picked" | "feedback">
>;

/** Changes an article's state wherever it is loaded: in every list, where its
    row stays in place (a read row is dimmed until the next refresh; Starred
    hides an unstarred one, Picked an unpicked one, markedPages()), and in the reader. Other rows
    keep their objects, so only its row re-renders. */
export function patchItem(
	queryClient: QueryClient,
	id: number,
	patch: ItemPatch,
) {
	patchItems(queryClient, [id], patch);
}

/** patchItem() for several articles at once, such as Mark all as read's. */
export function patchItems(
	queryClient: QueryClient,
	ids: readonly number[],
	patch: ItemPatch,
) {
	for (const changes of loads) addChange(changes, ids, patch);
	patchRows(queryClient, ids, patch);
	for (const id of ids) {
		queryClient.setQueryData<Item>(
			itemKey(id),
			(item) => item && { ...item, ...patch },
		);
	}
}

/** The state changes made here, by article. */
export type Changes = Map<number, ItemPatch>;

// Of each load under way, the changes made since it began: its answer may
// predate them.
const loads = new Set<Changes>();

export function addChange(
	changes: Changes,
	ids: readonly number[],
	patch: ItemPatch,
) {
	for (const id of ids) changes.set(id, { ...changes.get(id), ...patch });
}

/** Loads an article or a page of a list and puts the changes made meanwhile
    over it with `apply`; `changes` holds those still on their way to the
    server as it begins. */
export async function loadOverChanges<T>(
	load: () => Promise<T>,
	apply: (loaded: T, changes: Changes) => T,
	changes: Changes,
): Promise<T> {
	loads.add(changes);
	try {
		return apply(await load(), changes);
	} finally {
		loads.delete(changes);
	}
}

/** Rows show no feedback. */
function rowPatchOf({ feedback: _, ...patch }: ItemPatch) {
	return patch;
}

/** A loaded page of a list with `changes` over its rows. */
export function pageWith<T extends { items: { id: number }[] }>(
	page: T,
	changes: Changes,
): T {
	if (!page.items.some(({ id }) => changes.has(id))) return page;
	return {
		...page,
		items: page.items.map((row) => ({
			...row,
			...rowPatchOf(changes.get(row.id) ?? {}),
		})),
	};
}

/** A loaded article with `changes` over it and its story. */
export function itemWith(item: Item, changes: Changes): Item {
	return {
		...item,
		...changes.get(item.id),
		story: item.story.map((member) => ({
			...member,
			read: changes.get(member.id)?.read ?? member.read,
		})),
	};
}

/** Shows a loaded article's state, and its story's, in the lists' rows. */
export function showInRows(queryClient: QueryClient, item: Item) {
	const { id, read, starred, picked, story } = item;
	patchRows(queryClient, [id], { read, starred, picked });
	for (const read of [true, false]) {
		const members = story.filter((member) => member.read === read);
		patchRows(
			queryClient,
			members.map((member) => member.id),
			{ read },
		);
	}
}

/** Changes rows in every list; those that show it already keep their object. */
function patchRows(
	queryClient: QueryClient,
	ids: readonly number[],
	patch: ItemPatch,
) {
	const patched = new Set(ids);
	const rowPatch = rowPatchOf(patch);
	const fields = Object.entries(rowPatch) as [keyof typeof rowPatch, boolean][];
	const differs = (row: ItemPage["items"][number]) =>
		patched.has(row.id) && fields.some(([key, value]) => row[key] !== value);
	const has = (page: ItemPage) => page.items.some(differs);
	queryClient.setQueriesData<InfiniteData<ItemPage>>(
		{ queryKey: ITEMS_KEY },
		(data) => {
			if (!data?.pages.some(has)) return data;
			return {
				...data,
				pages: data.pages.map((page) =>
					has(page)
						? {
								...page,
								items: page.items.map((i) =>
									differs(i) ? { ...i, ...rowPatch } : i,
								),
							}
						: page,
				),
			};
		},
	);
}

/** Starred's or Picked's rows (`mark`) without the articles unstarred or
    unpicked since the list loaded, except `open`: the list passes null for
    the rows it shows, and the open article for the ones Previous and Next
    step through, so that they keep their place until the reader moves on.
    The cached pages keep every row, so Undo brings one back in place. The
    same pages come back while nothing is taken out. */
export function markedPages<
	T extends { items: { id: number; starred: boolean; picked: boolean }[] },
>(
	pages: readonly T[],
	open: number | null,
	mark: "starred" | "picked",
): readonly T[] {
	const kept = (item: { id: number; starred: boolean; picked: boolean }) =>
		item[mark] || item.id === open;
	if (pages.every((page) => page.items.every(kept))) return pages;
	return pages.map((page) =>
		page.items.every(kept) ? page : { ...page, items: page.items.filter(kept) },
	);
}

/** A list's pages without the articles an earlier page has: an article that
    takes an older date while the list loads comes again further down. */
export function withoutRepeats<Page extends { items: { id: number }[] }>(
	data: InfiniteData<Page>,
): InfiniteData<Page> {
	const seen = new Set<number>();
	return {
		...data,
		pages: data.pages.map((page) => {
			const items = page.items.filter(
				({ id }) => seen.size < seen.add(id).size,
			);
			return items.length < page.items.length ? { ...page, items } : page;
		}),
	};
}

/** Whether reloading the query would move rows under the user: a loaded
    list reloads only on Refresh. */
export function isLoadedList(query: {
	queryKey: readonly unknown[];
	state: { data: unknown };
}): boolean {
	return query.queryKey[0] === ITEMS_KEY[0] && query.state.data !== undefined;
}

/** The query key of a view's list, for its choices. */
export function itemsKey(view: ListView, { unread, top, oldest }: ListChoice) {
	// The direction is Latest's: one key per request.
	return [...ITEMS_KEY, filterKey(view), unread, top, !top && oldest] as const;
}

/** The list view of a route; search has a list of its own. */
export function listViewOf(route: ListRoute): ListView | null {
	switch (route.view) {
		case "stream":
		case "today":
		case "starred":
		case "picked":
			return { view: route.view };
		case "source":
		case "saved":
		case "topic":
		case "category":
		case "trend":
			return { view: route.view, id: route.id };
		default:
			return null;
	}
}

/** The articles of the view that arrived after its list was loaded, for the
    "N new" banner. New articles aren't starred. */
export function newCount(view: ListView, status?: Status): number {
	const counts = status?.new;
	if (!counts || isMarkView(view)) return 0;
	return viewCount(view, counts);
}

/** A view's count in the status poll's `unread` or `new` counts. */
function viewCount(view: ListView, counts: Counts): number {
	if (view.view === "stream") return counts.stream;
	if (view.view === "today") return counts.today;
	if (isMarkView(view)) return 0;
	const views =
		view.view === "source"
			? counts.sources
			: view.view === "saved"
				? counts.saved
				: view.view === "topic"
					? counts.topics
					: view.view === "trend"
						? counts.trends
						: counts.categories;
	return views.find((s) => s.id === view.id)?.count ?? 0;
}

/** The unread articles Mark all as read marks in the shown list: those of
    the view, less the ones that arrived after the list was loaded. Until the
    poll has counted those still unread, every new one is left out. */
export function markAllCount(view: ListView, status?: Status): number {
	if (!status) return 0;
	const unread = viewCount(view, status.unread);
	return Math.max(0, unread - (status.new_unread ?? newCount(view, status)));
}

/** The article `j` (`delta` 1) or `k` (-1) opens from the open one: its
    neighbor in the loaded list, or the first when none of them is open. */
export function stepTo(
	ids: readonly number[],
	open: number | null,
	delta: 1 | -1,
): number | null {
	const index = open === null ? -1 : ids.indexOf(open);
	if (index < 0) return ids[0] ?? null;
	return ids[index + delta] ?? null;
}
