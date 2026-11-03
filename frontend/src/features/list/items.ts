import { filterKey, type ListView } from "../../app/boot";
import type { ListRoute } from "../../app/router";
import type { Status } from "../../lib/apiTypes";

export const ITEMS_KEY = ["items"] as const;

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
