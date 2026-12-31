// SPDX-License-Identifier: AGPL-3.0-only

import { useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";
import type { QueryChoice } from "../../lib/heldQuery";

export const SAVED_SEARCHES_KEY = ["saved-searches"] as const;

/** The saved searches, sorted by name. */
export function useSavedSearches(choice: QueryChoice = {}) {
	return useQuery({
		...choice,
		queryKey: SAVED_SEARCHES_KEY,
		queryFn: ({ signal }) => api("get", "/api/saved-searches", { signal }),
	});
}
