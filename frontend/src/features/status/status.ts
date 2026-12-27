// SPDX-License-Identifier: AGPL-3.0-only

import type { QueryClient } from "@tanstack/react-query";
import { ApiError } from "../../lib/api";
import type { Status } from "../../lib/apiTypes";

export const STATUS_KEY = ["status"] as const;

/** The poll interval, also the longest wait between retries. */
export const STATUS_INTERVAL = 60_000;

/** The wait before retry `failures` (from 0) while Feedora can't be reached:
 * 2 s, doubling up to the poll interval. */
export function retryDelay(failures: number): number {
	return Math.min(2000 * 2 ** failures, STATUS_INTERVAL);
}

export function isNetworkError(error: unknown): boolean {
	return error instanceof ApiError && error.code === "network_error";
}

/** Whether the server runs another version than this bundle, which then
 * needs a reload. Unknown before the first status. */
export function isNewVersion(
	server: string | undefined,
	bundle: string,
): boolean {
	return server !== undefined && server !== bundle;
}

// The newest article when the shown list was loaded, which the poll sends as
// `since` to count the articles that arrived after it.
let since: string | null = null;

export function statusSince(): string | null {
	return since;
}

/** Records the list's newest article, null once no list is shown. The new
    counts so far were for another list: they are cleared, and a poll still
    on its way with the old marker is replaced by one with the new marker. */
export function setStatusSince(
	marker: string | null,
	queryClient: QueryClient,
) {
	if (marker === since) return;
	const previous = since;
	since = marker;
	queryClient.setQueryData<Status>(
		STATUS_KEY,
		(status) => status && { ...status, new: null },
	);
	// A poll without a marker counts nothing new.
	if (previous !== null) {
		void queryClient.refetchQueries({ queryKey: STATUS_KEY });
	}
}
