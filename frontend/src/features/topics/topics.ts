// SPDX-License-Identifier: AGPL-3.0-only

import { useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";
import type { QueryChoice } from "../../lib/heldQuery";
import { byName } from "../../lib/names";

export const TOPICS_KEY = ["topics"] as const;

/** The topics, sorted by name. */
export function useTopics(choice: QueryChoice = {}) {
	return useQuery({
		...choice,
		queryKey: TOPICS_KEY,
		queryFn: ({ signal }) => api("get", "/api/topics", { signal }),
		select: byName,
	});
}
