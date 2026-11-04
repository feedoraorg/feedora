import type { InfiniteData, QueryClient } from "@tanstack/react-query";
import { filterKey, type ListView } from "../../app/boot";
import type { ListRoute } from "../../app/router";
import type { Item, ItemPage, Status } from "../../lib/apiTypes";

export const ITEMS_KEY = ["items"] as const;

/** The query key of one article, as the reader shows it. */
export function itemKey(id: number) {
	return ["item", id] as const;
}

export type ItemPatch = Partial<Pick<Item, "read" | "starred" | "feedback">>;

/** Changes an article's state wherever it is loaded: in every list, where its
    row stays in place (a read row is dimmed until the next refresh), and in
    the reader. Other rows keep their objects, so only its row re-renders. */
export function patchItem(
	queryClient: QueryClient,
	id: number,
	patch: ItemPatch,
) {
	// Rows show no feedback.
	const { feedback: _, ...rowPatch } = patch;
	queryClient.setQueriesData<InfiniteData<ItemPage>>(
		{ queryKey: ITEMS_KEY },
		(data) => {
			if (!data?.pages.some((page) => page.items.some((i) => i.id === id)))
				return data;
			return {
				...data,
				pages: data.pages.map((page) =>
					page.items.some((i) => i.id === id)
						? {
								...page,
								items: page.items.map((i) =>
									i.id === id ? { ...i, ...rowPatch } : i,
								),
							}
						: page,
				),
			};
		},
	);
	queryClient.setQueryData<Item>(
		itemKey(id),
		(item) => item && { ...item, ...patch },
	);
}

/** Whether reloading the query would move rows under the user: a loaded
    list reloads only on Refresh. */
export function isLoadedList(query: {
	queryKey: readonly unknown[];
	state: { data: unknown };
}): boolean {
	return query.queryKey[0] === ITEMS_KEY[0] && query.state.data !== undefined;
}

/** The query key of a view's list, Unread or All. */
export function itemsKey(view: ListView, unread: boolean) {
	return [...ITEMS_KEY, filterKey(view), unread] as const;
}

/** The list view of a route; search and topics have lists of their own. */
export function listViewOf(route: ListRoute): ListView | null {
	switch (route.view) {
		case "stream":
		case "starred":
			return { view: route.view };
		case "source":
			return { view: "source", id: route.id };
		default:
			return null;
	}
}

/** The articles of the view that arrived after its list was loaded, for the
    "N new" banner. New articles aren't starred. */
export function newCount(view: ListView, status?: Status): number {
	const counts = status?.new;
	if (!counts || view.view === "starred") return 0;
	if (view.view === "stream") return counts.stream;
	return counts.sources.find((s) => s.id === view.id)?.count ?? 0;
}
