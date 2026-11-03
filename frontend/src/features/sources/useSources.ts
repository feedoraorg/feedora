import { useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";
import { SOURCES_KEY } from "./sources";

/** Every source, sorted by name. */
export function useSources() {
	return useQuery({
		queryKey: SOURCES_KEY,
		queryFn: ({ signal }) => api("get", "/api/sources", { signal }),
	});
}
