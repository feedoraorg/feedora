// SPDX-License-Identifier: AGPL-3.0-only

import { useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";
import type { QueryChoice } from "../../lib/heldQuery";
import { byName } from "../../lib/names";

export const CATEGORIES_KEY = ["categories"] as const;

/** The categories sources are in, sorted by name (product §2). */
export function useCategories(choice: QueryChoice = {}) {
	return useQuery({
		...choice,
		queryKey: CATEGORIES_KEY,
		queryFn: ({ signal }) => api("get", "/api/categories", { signal }),
		select: byName,
	});
}

/** The longest category name the API takes. */
export const MAX_CATEGORY = 100;
