// SPDX-License-Identifier: AGPL-3.0-only

import {
	MutationCache,
	type Query,
	QueryCache,
	QueryClient,
} from "@tanstack/react-query";
import { isSignedOut, toSignIn } from "../features/auth/signIn";
import { isLoadedList } from "../features/list/items";
import {
	isNetworkError,
	retryDelay,
	STATUS_KEY,
} from "../features/status/status";
import { ApiError } from "../lib/api";

// A request that can't reach Feedora polls the status at once, which shows the
// connection banner and retries with backoff (features/status), unless it is
// retrying already. A request refused for want of a session opens sign-in, or
// setup. Also for requests made outside queries, such as streams.
export function onRequestError(error: unknown) {
	toSignIn(error);
	if (isNetworkError(error)) void pollStatus();
}

/** Resolves once the status answers. */
export const pollStatus = () =>
	queryClient.refetchQueries(
		{ queryKey: STATUS_KEY },
		{ cancelRefetch: false },
	);

// How many times in a row each query couldn't reach Feedora.
const unreached = new WeakMap<Query<unknown, unknown, unknown>, number>();

// Once the status answers, a query that couldn't reach Feedora is asked
// again, even when the outage was too short for the banner: at once the
// first time, then with the status's backoff, or one route that fails behind
// a healthy status would be asked again without a pause. A loaded list isn't
// reloaded, so that its rows don't move: its next page offers Try again.
function onQueryError(error: unknown, query: Query<unknown, unknown, unknown>) {
	toSignIn(error);
	if (!isNetworkError(error)) return;
	const failures = unreached.get(query) ?? 0;
	unreached.set(query, failures + 1);
	const again = () =>
		void queryClient.invalidateQueries({
			predicate: (each) =>
				each === query &&
				isNetworkError(each.state.error) &&
				!isLoadedList(each),
		});
	void pollStatus().then(() => {
		if (failures === 0) again();
		else setTimeout(again, retryDelay(failures - 1));
	});
}

const isMissing = (error: Error) =>
	error instanceof ApiError && error.status === 404;

export const queryClient = new QueryClient({
	queryCache: new QueryCache({
		onError: onQueryError,
		onSuccess: (_, query) => void unreached.delete(query),
	}),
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
