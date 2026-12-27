// SPDX-License-Identifier: AGPL-3.0-only

import { useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";

export const SUGGESTIONS_KEY = ["topic-suggestions"] as const;

export const fetchSuggestions = ({ signal }: { signal?: AbortSignal }) =>
	api("get", "/api/topics/suggestions", { signal });

/** How often the dialog asks how a call under way goes. */
const CALL_POLL_MS = 1_000;

/** The pending topic suggestions, the uncovered stories and the last call.
    A call runs in the background: asked again while it runs. */
export function useSuggestions(enabled = true) {
	return useQuery({
		queryKey: SUGGESTIONS_KEY,
		queryFn: fetchSuggestions,
		enabled,
		refetchInterval: (query) =>
			query.state.data?.call.running ? CALL_POLL_MS : false,
	});
}
