// SPDX-License-Identifier: AGPL-3.0-only

import { MutationCache, QueryCache, QueryClient } from "@tanstack/react-query";
import { isSignedOut, toSignIn } from "../features/auth/signIn";
import { isLoadedList } from "../features/list/items";
import { isNetworkError, STATUS_KEY } from "../features/status/status";
import { ApiError } from "../lib/api";

// A request that can't reach Feedora polls the status at once, which shows the
// connection banner and retries with backoff (features/status), unless it is
// retrying already. Once the status answers, the queries that failed so
// refetch, even when the outage was too short for the banner. A loaded list
// isn't reloaded, so that its rows don't move: its next page offers Try again.
// A request refused for want of a session opens sign-in, or setup. Also for
// requests made outside queries, such as streams.
export function onRequestError(error: unknown) {
	toSignIn(error);
	if (!isNetworkError(error)) return;
	void queryClient
		.refetchQueries({ queryKey: STATUS_KEY }, { cancelRefetch: false })
		.then(() =>
			queryClient.invalidateQueries({
				predicate: (query) =>
					isNetworkError(query.state.error) && !isLoadedList(query),
			}),
		);
}

const isMissing = (error: Error) =>
	error instanceof ApiError && error.status === 404;

export const queryClient = new QueryClient({
	queryCache: new QueryCache({ onError: onRequestError }),
	mutationCache: new MutationCache({ onError: onRequestError }),
	defaultOptions: {
		queries: {
			// The status poll retries for them: a query fails at once when
			// Feedora can't be reached. What doesn't exist, such as a list whose
			// trend is gone, is said at once too; other failures retry as usual.
			retry: (failures, error) =>
				!isNetworkError(error) &&
				!isSignedOut(error) &&
				!isMissing(error) &&
				failures < 3,
		},
		// Offline, a change fails at once and the connection banner says why:
		// one that waited for the network would be sent long after, even once
		// cancelled, or lost with the tab.
		mutations: { networkMode: "always" },
	},
});
