// SPDX-License-Identifier: AGPL-3.0-only

import { useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";

export const CATEGORIES_KEY = ["categories"] as const;

/** The categories sources are in, sorted by name (product §2). */
export function useCategories() {
	return useQuery({
		queryKey: CATEGORIES_KEY,
		queryFn: ({ signal }) => api("get", "/api/categories", { signal }),
	});
}

/** The longest category name the API takes. */
export const MAX_CATEGORY = 100;
