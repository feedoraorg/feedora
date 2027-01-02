// SPDX-License-Identifier: AGPL-3.0-only

import type { QueryClient } from "@tanstack/react-query";
import type { ListView } from "../../app/boot";
import { ApiError } from "../../lib/api";
import type { Status } from "../../lib/apiTypes";

export const STATUS_KEY = ["status"] as const;

/** The poll interval, also the longest wait between retries. */
export const STATUS_INTERVAL = 60_000;

/** The wait before retry `failures` (from 0) while Feedora can't be reached:
 * 2 s, doubling up to the poll interval, or `most`. */
export function retryDelay(failures: number, most = STATUS_INTERVAL): number {
	return Math.min(2000 * 2 ** failures, most);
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
// `since` to count the articles that arrived after it, and that list.
let since: string | null = null;
let shown: ListView | null = null;

/** What the poll asks with. */
export function statusQuery() {
	return {
		since,
		view: shown?.view,
		id: shown && "id" in shown ? shown.id : undefined,
	};
}

const isSame = (a: ListView | null, b: ListView | null) =>
	a?.view === b?.view &&
	(a && "id" in a ? a.id : null) === (b && "id" in b ? b.id : null);

/** Records the list's newest article and the list, null once none is shown.
    The new counts so far were for another list: they are cleared, and a poll
    still on its way with the old marker is replaced by one with the new
    marker. Another list with the same marker keeps the counts of every view,
    without a poll of its own. */
export function setStatusList(
	marker: string | null,
	view: ListView | null,
	queryClient: QueryClient,
) {
	if (marker === since) {
		if (isSame(view, shown)) return;
		shown = view;
		queryClient.setQueryData<Status>(
			STATUS_KEY,
			(status) => status && { ...status, new_unread: null },
		);
		// One on its way would answer for the other list.
		if (queryClient.isFetching({ queryKey: STATUS_KEY }))
			void queryClient.refetchQueries({ queryKey: STATUS_KEY });
		return;
	}
	const previous = since;
	since = marker;
	shown = view;
	queryClient.setQueryData<Status>(
		STATUS_KEY,
		(status) => status && { ...status, new: null, new_unread: null },
	);
	// A poll without a marker counts nothing new.
	if (previous !== null) {
		void queryClient.refetchQueries({ queryKey: STATUS_KEY });
	}
}
