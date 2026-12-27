// SPDX-License-Identifier: AGPL-3.0-only

import { useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";

const TRENDS_KEY = ["trends"] as const;

// Trends are worked out again at most every 30 minutes (product §5).
const EVERY = 5 * 60_000;

/** The current trends, strongest first, and whether Trending can find any. */
export function useTrends() {
	return useQuery({
		queryKey: TRENDS_KEY,
		queryFn: ({ signal }) => api("get", "/api/trends", { signal }),
		refetchInterval: EVERY,
	});
}

/** Trend `id`'s name and whether it has ended, for its list's header. */
export function useTrend(id: number, { enabled = true } = {}) {
	return useQuery({
		queryKey: [...TRENDS_KEY, id],
		queryFn: ({ signal }) =>
			api("get", "/api/trends/{trend_id}", { path: { trend_id: id }, signal }),
		enabled,
	});
}
