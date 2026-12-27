// SPDX-License-Identifier: AGPL-3.0-only

import { useQuery } from "@tanstack/react-query";
import { filterKey, listQuery } from "../../app/boot";
import type { ListRoute } from "../../app/router";
import { api } from "../../lib/api";
import { useListChoice } from "../list/filter";
import { listViewOf } from "../list/items";
import type { ListedArticle } from "../list/shownList";

type Around = { previous: ListedArticle | null; next: ListedArticle | null };

/** Previous and Next of an article the shown list doesn't hold, as when
    opened by its URL: read in an Unread view, or pages away. They come from
    the server, in the view and order of the route; null while `isNeeded` is
    false, in views without a list (search) and until they load. */
export function useNeighbors(
	route: ListRoute,
	itemId: number,
	isNeeded: boolean,
): Around | null {
	const view = listViewOf(route);
	// The choices of the route's view; Stream's, unused, in other routes.
	const choice = useListChoice(view ?? { view: "stream" });
	const around = useQuery({
		queryKey: [
			"neighbors",
			itemId,
			view && filterKey(view),
			choice.unread,
			choice.top,
			!choice.top && choice.oldest,
		],
		queryFn: ({ signal }) =>
			api("get", "/api/items/{item_id}/neighbors", {
				signal,
				path: { item_id: itemId },
				query: listQuery(view ?? { view: "stream" }, choice),
			}),
		enabled: isNeeded && view !== null,
		// Fixed while the article is open, as the list is (ItemList).
		staleTime: Infinity,
		gcTime: 0,
		refetchOnWindowFocus: false,
		refetchOnReconnect: false,
	});
	return isNeeded && around.data ? around.data : null;
}
