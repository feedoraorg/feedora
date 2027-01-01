// SPDX-License-Identifier: AGPL-3.0-only

import { queryOptions, useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";
import {
	isNetworkError,
	retryDelay,
	STATUS_INTERVAL,
	STATUS_KEY,
	statusQuery,
} from "./status";

// For every reader of the status: the query follows the options of the last
// one shown, whoever asks.
const STATUS = queryOptions({
	queryKey: STATUS_KEY,
	queryFn: ({ signal }) =>
		api("get", "/api/status", {
			signal,
			isQuick: true,
			query: statusQuery(),
		}),
	retry: (_, error) => isNetworkError(error),
	// A request made while the browser is offline costs nothing: asked often,
	// so that the banner goes soon after the network is back.
	retryDelay: (failures) => retryDelay(navigator.onLine ? failures : 0),
});

/** `GET /api/status` every 60 s while the tab is visible, and again when it
 * becomes visible, with the shown list's newest article as `since`. While
 * Feedora can't be reached it retries with backoff instead, and
 * `isUnreachable` holds from the first failure until a success. */
export function useStatus() {
	const query = useQuery({
		...STATUS,
		refetchInterval: STATUS_INTERVAL,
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
	return useQuery({ ...STATUS, enabled: false }).data;
}
