// SPDX-License-Identifier: AGPL-3.0-only

import { queryOptions, useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";
import { isFeedoraAway } from "../offline/reach";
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
	retryDelay: (failures) =>
		retryDelay(
			navigator.onLine ? failures : 0,
			// Reading offline goes on at the server soon after it is back too.
			isFeedoraAway() ? 15_000 : undefined,
		),
});

/** `GET /api/status` every 60 s while the tab is visible, and again when it
 * becomes visible, with the shown list's newest article as `since`. While
 * Feedora can't be reached it retries with backoff instead, and
 * `isUnreachable` holds from the first failure until a success. For the shell's
 * banners alone: each polling observer keeps a timer of its own. */
export function useStatusPoll() {
	const query = useQuery({ ...STATUS, refetchInterval: STATUS_INTERVAL });
	return {
		data: query.data,
		isUnreachable:
			query.failureCount > 0 && isNetworkError(query.failureReason),
	};
}

/** The latest status, asked again when the part of the page that reads it
 * opens. */
export function useStatus() {
	return useQuery(STATUS);
}

/** The latest status, for a part that opens often, such as the reader's: it
 * never asks the server itself. */
export function useStatusData() {
	return useQuery({ ...STATUS, enabled: false }).data;
}
