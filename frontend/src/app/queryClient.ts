import { MutationCache, QueryCache, QueryClient } from "@tanstack/react-query";
import { isNetworkError, STATUS_KEY } from "../features/status/status";

// A request that can't reach Feedora polls the status at once, which shows the
// connection banner and retries with backoff (features/status), unless it is
// retrying already. Once the status answers, the queries that failed so
// refetch, even when the outage was too short for the banner.
function onError(error: unknown) {
	if (!isNetworkError(error)) return;
	void queryClient
		.refetchQueries({ queryKey: STATUS_KEY }, { cancelRefetch: false })
		.then(() =>
			queryClient.invalidateQueries({
				predicate: (query) => isNetworkError(query.state.error),
			}),
		);
}

export const queryClient = new QueryClient({
	queryCache: new QueryCache({ onError }),
	mutationCache: new MutationCache({ onError }),
	defaultOptions: {
		queries: {
			// The status poll retries for them: a query fails at once when
			// Feedora can't be reached, and other failures retry as usual.
			retry: (failures, error) => !isNetworkError(error) && failures < 3,
		},
	},
});
