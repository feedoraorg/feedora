// SPDX-License-Identifier: AGPL-3.0-only

import { useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";

export const TOPICS_KEY = ["topics"] as const;

/** The topics, sorted by name. */
export function useTopics() {
	return useQuery({
		queryKey: TOPICS_KEY,
		queryFn: ({ signal }) => api("get", "/api/topics", { signal }),
	});
}
