// SPDX-License-Identifier: AGPL-3.0-only

import { useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";
import {
	isNetworkError,
	retryDelay,
	STATUS_INTERVAL,
	STATUS_KEY,
	statusSince,
} from "./status";

/** `GET /api/status` every 60 s while the tab is visible, and again when it
 * becomes visible, with the shown list's newest article as `since`. While
 * Feedora can't be reached it retries with backoff instead, and
 * `isUnreachable` holds from the first failure until a success. */
export function useStatus() {
	const query = useQuery({
		queryKey: STATUS_KEY,
		queryFn: ({ signal }) =>
			api("get", "/api/status", { signal, query: { since: statusSince() } }),
		refetchInterval: STATUS_INTERVAL,
		// Fetched even when the browser says it's offline, so that the banner
		// shows and the retries detect the way back.
		networkMode: "always",
		retry: (_, error) => isNetworkError(error),
		retryDelay,
	});
	return {
		...query,
		isUnreachable:
			query.failureCount > 0 && isNetworkError(query.failureReason),
	};
}

/** The latest status, for a part of the page that only reads it: it never
 * asks the server itself, so the polling stays the shell's alone (each
 * polling observer would keep a timer of its own). */
export function useStatusData() {
	return useQuery({
		queryKey: STATUS_KEY,
		queryFn: ({ signal }) =>
			api("get", "/api/status", { signal, query: { since: statusSince() } }),
		enabled: false,
	}).data;
}
