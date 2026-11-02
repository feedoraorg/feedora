import { useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";
import {
	isNetworkError,
	retryDelay,
	STATUS_INTERVAL,
	STATUS_KEY,
} from "./status";

/** `GET /api/status` every 60 s while the tab is visible, and again when it
 * becomes visible. While Feedora can't be reached it retries with backoff
 * instead, and `isUnreachable` holds from the first failure until a success. */
export function useStatus() {
	const query = useQuery({
		queryKey: STATUS_KEY,
		queryFn: ({ signal }) => api("get", "/api/status", { signal }),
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
