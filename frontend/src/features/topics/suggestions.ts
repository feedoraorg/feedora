import { useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";

export const SUGGESTIONS_KEY = ["topic-suggestions"] as const;

export const fetchSuggestions = ({ signal }: { signal?: AbortSignal }) =>
	api("get", "/api/topics/suggestions", { signal });

/** The pending topic suggestions, the uncovered stories and the last call. */
export function useSuggestions(enabled = true) {
	return useQuery({
		queryKey: SUGGESTIONS_KEY,
		queryFn: fetchSuggestions,
		enabled,
	});
}
