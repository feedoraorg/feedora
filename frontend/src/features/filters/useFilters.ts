import {
	type InfiniteData,
	useInfiniteQuery,
	useMutation,
	useQuery,
	useQueryClient,
} from "@tanstack/react-query";
import { ApiError, api } from "../../lib/api";
import type { HiddenPage } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { showToast } from "../../ui/toasts";
import { ITEMS_KEY } from "../list/items";
import { isNetworkError, STATUS_KEY } from "../status/status";
import { HIDDEN_KEY, RULES_KEY, withoutItem } from "./filters";

/** Every filter rule, in the order they are tried. */
export function useRules() {
	return useQuery({
		queryKey: RULES_KEY,
		queryFn: ({ signal }) => api("get", "/api/filters", { signal }),
	});
}

/** The articles hidden in the last 30 days, last hidden first, a page at a
    time. Loaded once per visit, so that rows never move under the pointer. */
export function useHidden() {
	return useInfiniteQuery({
		queryKey: HIDDEN_KEY,
		queryFn: ({ signal, pageParam }) =>
			api("get", "/api/filters/hidden", {
				signal,
				query: pageParam ? { cursor: pageParam } : {},
			}),
		initialPageParam: null as string | null,
		getNextPageParam: (page) => page.next_cursor,
		staleTime: Number.POSITIVE_INFINITY,
		refetchOnWindowFocus: false,
		// Opening the section again shows what was hidden since.
		gcTime: 0,
	});
}

/** Shows a hidden article again: it leaves Recently hidden, with a notice,
    and the lists, counts and its rule's count are loaded again. An article
    gone meanwhile, purged or deleted with its source, leaves too. `onLeave`
    runs just before it leaves. */
export function useRestore(onLeave: () => void) {
	const queryClient = useQueryClient();
	const remove = async (id: number) => {
		await queryClient.cancelQueries({ queryKey: HIDDEN_KEY });
		onLeave();
		queryClient.setQueryData<InfiniteData<HiddenPage, string | null>>(
			HIDDEN_KEY,
			(data) => data && withoutItem(data, id),
		);
	};
	return useMutation({
		mutationFn: (id: number) =>
			api("post", "/api/items/{item_id}/restore", { path: { item_id: id } }),
		onSuccess: async (_, id) => {
			await remove(id);
			showToast(t("hidden.restored"));
			for (const queryKey of [RULES_KEY, ITEMS_KEY, STATUS_KEY]) {
				void queryClient.invalidateQueries({ queryKey });
			}
		},
		onError: async (error, id) => {
			if (error instanceof ApiError && error.code === "not_found") {
				await remove(id);
				showToast(t("hidden.gone"));
			} else if (!isNetworkError(error)) {
				// The connection banner reports a server that can't be reached.
				showToast(t("hidden.restoreFailed"));
			}
		},
	});
}
