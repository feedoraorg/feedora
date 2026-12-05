import { useIsMutating, useMutation, useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";
import { t } from "../../lib/i18n";
import { showToast } from "../../ui/toasts";
import { isNetworkError, STATUS_INTERVAL } from "../status/status";
import { SOURCES_KEY, sourceName, withSender } from "./sources";

/** Every source, sorted by name. `isWatched`: fetched again with each
    status poll, while a source's state may change. */
export function useSources({ isWatched = false } = {}) {
	return useQuery({
		queryKey: SOURCES_KEY,
		queryFn: ({ signal }) => api("get", "/api/sources", { signal }),
		refetchInterval: isWatched && STATUS_INTERVAL,
	});
}

/** The name to show for a source an article lists, which has no kind: Saved
    pages in the interface language (`sourceName`), an email's sender after
    its folder (`withSender`). */
export function useSourceName(): (source: {
	id: number;
	title: string;
	sender?: string | null;
}) => string {
	const { data } = useSources();
	const pages = data?.find((source) => source.kind === "pages");
	return (source) =>
		withSender(
			pages && source.id === pages.id ? sourceName(pages) : source.title,
			source,
		);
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
		networkMode: "always",
		onSuccess: () => showToast(t("sources.refreshing")),
		onError: (error) => {
			// A lost connection shows its banner instead.
			if (!isNetworkError(error)) showToast(t("sources.refreshFailed"));
		},
	});
	return () => {
		if (!isPending) mutate();
	};
}
