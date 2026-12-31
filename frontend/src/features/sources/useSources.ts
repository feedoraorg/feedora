// SPDX-License-Identifier: AGPL-3.0-only

import {
	queryOptions,
	useIsMutating,
	useMutation,
	useQuery,
} from "@tanstack/react-query";
import { api } from "../../lib/api";
import type { QueryChoice } from "../../lib/heldQuery";
import { t } from "../../lib/i18n";
import { showToast } from "../../ui/toasts";
import { STATUS_INTERVAL } from "../status/status";
import { toastFailure } from "../status/toastFailure";
import { SOURCES_KEY, sourceName, withSender } from "./sources";

const sourcesQuery = queryOptions({
	queryKey: SOURCES_KEY,
	queryFn: ({ signal }) => api("get", "/api/sources", { signal }),
});

/** Every source, sorted by name. `isWatched`: fetched again with each
    status poll, while a source's state may change. */
export function useSources({
	isWatched = false,
	...choice
}: QueryChoice & { isWatched?: boolean } = {}) {
	return useQuery({
		...sourcesQuery,
		...choice,
		refetchInterval: isWatched && STATUS_INTERVAL,
	});
}

/** The name to show for a source an article lists, which has no kind: Saved
    pages in the interface language (`sourceName`), an email's sender after
    its folder (`withSender`). For a list, once rather than in each row: a new
    use of the query asks the server for every source again. */
export function useSourceName(): (source: {
	id: number;
	title: string;
	sender?: string | null;
}) => string {
	const { data: pages } = useQuery({
		...sourcesQuery,
		// Only a change of its name renders the component again.
		select: (sources) => {
			const found = sources.find((source) => source.kind === "pages");
			return found && { id: found.id, name: sourceName(found) };
		},
	});
	return (source) =>
		withSender(source.id === pages?.id ? pages.name : source.title, source);
}

const REFRESH_KEY = ["refresh-all"];

/** Refresh all: every active source is fetched now, except those fetched in
    the last 2 minutes. The new articles show as "N new" with the next status
    poll, so a toast says that it started. */
export function useRefreshAll(): () => void {
	// The button and the shortcut share one request at a time.
	const isPending = useIsMutating({ mutationKey: REFRESH_KEY }) > 0;
	const { mutate } = useMutation({
		mutationKey: REFRESH_KEY,
		mutationFn: () => api("post", "/api/sources/refresh"),
		onSuccess: () => showToast(t("sources.refreshing")),
		onError: (error) => toastFailure(error, t("sources.refreshFailed")),
	});
	return () => {
		if (!isPending) mutate();
	};
}
