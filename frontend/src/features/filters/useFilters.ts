import {
	type InfiniteData,
	type QueryClient,
	useInfiniteQuery,
	useMutation,
	useQuery,
	useQueryClient,
} from "@tanstack/react-query";
import { useRef } from "react";
import { ApiError, api, failedChange } from "../../lib/api";
import type { HiddenPage, Rule, RuleChange } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { showToast } from "../../ui/toasts";
import { ITEMS_KEY } from "../list/items";
import { isNetworkError, STATUS_KEY } from "../status/status";
import { toastFailure } from "../status/toastFailure";
import {
	HIDDEN_KEY,
	NEW_PARAMS,
	RULES_KEY,
	type RuleKind,
	withoutItem,
} from "./filters";

/** Every filter rule, in the order they are tried. Loaded once per visit:
    only this page changes them, and a reload in the middle of changes would
    show older states. A restore loads them again for the counts. */
export function useRules() {
	return useQuery({
		queryKey: RULES_KEY,
		queryFn: ({ signal }) => api("get", "/api/filters", { signal }),
		staleTime: Number.POSITIVE_INFINITY,
		refetchOnWindowFocus: false,
		gcTime: 0,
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
		networkMode: "online",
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
			} else toastFailure(error, t("hidden.restoreFailed"));
		},
	});
}

type Rules = Rule[];

/** Puts the server's copy of a rule in place of the loaded one. */
function putRule(queryClient: QueryClient, rule: Rule) {
	queryClient.setQueryData<Rules>(RULES_KEY, (rules) =>
		rules?.map((r) => (r.id === rule.id ? rule : r)),
	);
}

/** Changes the rule `id`, one change at a time in the order made. The switch
    and the scope show a change at once, before the next press reads them, and
    go back if it fails; parameters wait for the server, which checks them,
    and their editor shows its refusal. */
export function useChangeRule(id: number, onSaved: () => void) {
	const queryClient = useQueryClient();
	// Changes sent and not answered yet, those waiting their turn included.
	const pending = useRef(0);
	const patch = (fields: Pick<Rule, "enabled" | "scope">) =>
		queryClient.setQueryData<Rules>(RULES_KEY, (rules) =>
			rules?.map((r) => (r.id === id ? { ...r, ...fields } : r)),
		);
	const { mutateAsync } = useMutation({
		networkMode: "online",
		scope: { id: `filter-rule-${id}` },
		mutationFn: ({ change }: { change: RuleChange; previous?: Rule }) =>
			api("patch", "/api/filters/{rule_id}", {
				path: { rule_id: id },
				body: change,
			}),
		onSuccess: (rule) => {
			// A later change, still waiting, would be undone by this answer.
			if (pending.current === 1) putRule(queryClient, rule);
			onSaved();
		},
		onSettled: () => {
			pending.current -= 1;
		},
		onError: (error, { change, previous }) => {
			if (previous) patch(previous);
			// The connection banner reports a server that can't be reached.
			if (!change.params && !isNetworkError(error)) {
				showToast(failedChange(error, t("settings.saveFailed")));
			}
		},
	});
	// A change can be a function of the rule as it stands: a press made before
	// the page shows the one before it reads the cache, which has it already.
	return (made: RuleChange | ((rule: Rule) => RuleChange)) => {
		const current = queryClient
			.getQueryData<Rules>(RULES_KEY)
			?.find((r) => r.id === id);
		if (!current) return Promise.resolve();
		const change = typeof made === "function" ? made(current) : made;
		const previous = change.params ? undefined : current;
		if (previous) {
			void queryClient.cancelQueries({ queryKey: RULES_KEY });
			patch({
				enabled: change.enabled ?? previous.enabled,
				scope: change.scope ?? previous.scope,
			});
		}
		pending.current += 1;
		return mutateAsync({ change, previous });
	};
}

/** Adds a rule of a kind, on, for every source, with its default
    parameters. */
export function useAddRule(onAdded: (rule: Rule) => void) {
	const queryClient = useQueryClient();
	return useMutation({
		networkMode: "online",
		mutationFn: (kind: RuleKind) =>
			api("post", "/api/filters", {
				body: { kind, params: NEW_PARAMS[kind] },
			}),
		onSuccess: (rule) => {
			queryClient.setQueryData<Rules>(RULES_KEY, (rules) =>
				rules ? [...rules, rule] : rules,
			);
			onAdded(rule);
		},
		onError: (error) => toastFailure(error, t("filters.addFailed")),
	});
}

/** Deletes the rule `id` once its pending changes are answered; `true` shows
    the articles it hid again. */
export function useDeleteRule(id: number, onSaved: () => void) {
	const queryClient = useQueryClient();
	return useMutation({
		networkMode: "online",
		scope: { id: `filter-rule-${id}` },
		mutationFn: (restore: boolean) =>
			api("delete", "/api/filters/{rule_id}", {
				path: { rule_id: id },
				query: { restore },
			}),
		onSuccess: (_, restore) => {
			queryClient.setQueryData<Rules>(RULES_KEY, (rules) =>
				rules?.filter((r) => r.id !== id),
			);
			// Kept hidden, its articles name no rule from now on, and a new rule
			// can take the same id.
			void queryClient.invalidateQueries({ queryKey: HIDDEN_KEY });
			if (restore) {
				for (const queryKey of [ITEMS_KEY, STATUS_KEY]) {
					void queryClient.invalidateQueries({ queryKey });
				}
			}
			onSaved();
		},
	});
}
