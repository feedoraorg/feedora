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
	if (isNetworkError(error)) void refreshOnceReached();
}

/** Resolves once the status answers: to whether it did at the first try, so
    that no connection banner showed. */
export async function pollStatus(): Promise<boolean> {
	const cache = queryClient.getQueryCache();
	const isFailing = () =>
		Boolean(cache.find({ queryKey: STATUS_KEY })?.state.fetchFailureCount);
	let hasFailed = isFailing();
	const stop = cache.subscribe(() => {
		hasFailed ||= isFailing();
	});
	await queryClient.refetchQueries(
		{ queryKey: STATUS_KEY },
		{ cancelRefetch: false },
	);
	stop();
	return !hasFailed;
}

/** Reads again what the page shows, except loaded lists, whose rows would
    move: their failed next page waits for Try again. */
export const refreshShown = () =>
	queryClient.invalidateQueries({
		predicate: (query) =>
			query.queryKey[0] !== STATUS_KEY[0] && !isLoadedList(query),
	});

let isRefreshing = false;

// What was lost may be the answer alone, to a change that was made. After a
// banner, StatusBanners does it. Once for several failures.
async function refreshOnceReached() {
	if (isRefreshing) return;
	isRefreshing = true;
	const hadNoBanner = await pollStatus();
	isRefreshing = false;
	if (hadNoBanner) void refreshShown();
}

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
			// Sent even when the browser says it's offline: Feedora may be on
			// this machine, and a request that fails shows the banner, where one
			// that waits leaves the page blank without a word.
			networkMode: "always",
			refetchOnReconnect: true,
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
