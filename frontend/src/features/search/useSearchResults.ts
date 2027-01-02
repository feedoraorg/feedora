// SPDX-License-Identifier: AGPL-3.0-only

import {
	keepPreviousData,
	useInfiniteQuery,
	useQueryClient,
} from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../../lib/api";
import { loadOverChanges, pageWith, withoutRepeats } from "../list/items";
import { changesNow } from "../list/state";
import {
	isSearchable,
	type SearchFilters,
	searchKey,
	searchQuery,
} from "./search";

/** A search's pages of results, fetched once `q` has words to search; the
    search view's and Pick articles…' (product §5, §8). `key` changes with
    the words and filters, so a new search can start at the top. */
export function useSearchResults(q: string, filters: SearchFilters) {
	const queryClient = useQueryClient();
	const key = JSON.stringify(searchKey(q, filters));
	// The date range ends when the search started, so that its pages agree.
	const [started, setStarted] = useState(() => ({ key, at: Date.now() }));
	if (started.key !== key) setStarted({ key, at: Date.now() });
	const results = useInfiniteQuery({
		queryKey: searchKey(q, filters),
		queryFn: ({ pageParam, signal }) =>
			loadOverChanges(
				() =>
					api("get", "/api/search", {
						signal,
						query: {
							...searchQuery(q, filters, started.at),
							cursor: pageParam,
						},
					}),
				pageWith,
				changesNow(queryClient),
			),
		initialPageParam: null as string | null,
		getNextPageParam: (page) => page.next_cursor,
		// Those found on this device, which the server then finds again.
		select: withoutRepeats,
		enabled: isSearchable(q),
		// While typing, the results of the words so far stay until the next.
		placeholderData: keepPreviousData,
		// As the lists: rows never move under the user.
		staleTime: Infinity,
		gcTime: 0,
		refetchOnWindowFocus: false,
		refetchOnReconnect: false,
	});
	return { results, key };
}
