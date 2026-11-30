import {
	type InfiniteData,
	type QueryClient,
	useMutation,
	useQueryClient,
} from "@tanstack/react-query";
import { useCallback } from "react";
import { api } from "../../lib/api";
import type {
	Item,
	ItemPage,
	ItemState,
	StateChange,
} from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { showToast } from "../../ui/toasts";
import { isNetworkError, STATUS_KEY } from "../status/status";
import {
	ITEMS_KEY,
	type ItemPatch,
	itemKey,
	patchItem,
	patchItems,
} from "./items";

/** An article's state as loaded: the reader's copy knows its feedback, a
    list row doesn't. */
export type KnownState = ItemPatch;

/** The state of an article wherever it is loaded, the reader's copy first. */
export function knownState(
	queryClient: QueryClient,
	id: number,
): KnownState | undefined {
	const item = queryClient.getQueryData<Item>(itemKey(id));
	if (item) {
		return {
			read: item.read,
			starred: item.starred,
			picked: item.picked,
			feedback: item.feedback,
		};
	}
	for (const [, data] of queryClient.getQueriesData<InfiniteData<ItemPage>>({
		queryKey: ITEMS_KEY,
	})) {
		for (const page of data?.pages ?? []) {
			const row = page.items.find((i) => i.id === id);
			if (row)
				return { read: row.read, starred: row.starred, picked: row.picked };
		}
	}
	return undefined;
}

/** What a change shows at once, before the server answers. As on the
    server, 👎 on an unread article also marks it read. */
export function patchOf(change: StateChange, state?: KnownState): ItemPatch {
	const patch: ItemPatch = {};
	if (change.read !== undefined && change.read !== null)
		patch.read = change.read;
	if (change.starred !== undefined && change.starred !== null)
		patch.starred = change.starred;
	if (change.picked !== undefined && change.picked !== null)
		patch.picked = change.picked;
	if (change.feedback !== undefined) {
		patch.feedback = change.feedback;
		if (change.feedback === -1 && state?.read === false && !("read" in patch))
			patch.read = true;
	}
	return patch;
}

/** What undoes a failed change's patch: the fields it set and that nothing
    changed since get their earlier values back. */
export function revertOf(
	patch: ItemPatch,
	before: KnownState | undefined,
	now: KnownState | undefined,
): ItemPatch {
	const revert: Record<string, unknown> = {};
	for (const key of Object.keys(patch) as (keyof ItemPatch)[]) {
		const earlier = before?.[key];
		if (earlier !== undefined && now?.[key] === patch[key])
			revert[key] = earlier;
	}
	return revert as ItemPatch;
}

type Change = {
	id: number;
	change: StateChange;
	/** The toast when the change fails, if not the generic one. */
	failed?: string;
};

/** Changes an article's state: shown at once everywhere it is loaded, and
    rolled back with a toast if the server refuses it. A lost connection
    rolls it back too, and shows its banner instead of a toast: there is no
    offline queue. Changes reach the server one at a time, in order. */
export function useChangeState() {
	const queryClient = useQueryClient();
	const { mutate } = useMutation({
		mutationFn: ({ id, change }: Change) =>
			api("put", "/api/items/{item_id}/state", {
				path: { item_id: id },
				body: change,
			}),
		scope: { id: "item-state" },
		// Fails at once without a connection, rather than waiting for it.
		networkMode: "always",
		onMutate: async ({ id, change }) => {
			// A load of the article under way would answer with its state
			// before the change, and undo it on arrival.
			await queryClient.cancelQueries({ queryKey: itemKey(id) });
			const before = knownState(queryClient, id);
			const patch = patchOf(change, before);
			patchItem(queryClient, id, patch);
			return { before, patch };
		},
		onError: (error, { id, failed }, context) => {
			if (context) {
				const now = knownState(queryClient, id);
				patchItem(
					queryClient,
					id,
					revertOf(context.patch, context.before, now),
				);
			}
			if (!isNetworkError(error)) showToast(failed ?? t("item.changeFailed"));
		},
		onSuccess: (state, { id }) => {
			showStoryChange(queryClient, id, state);
			// The unread, starred and picked counts.
			return queryClient.invalidateQueries({ queryKey: STATUS_KEY });
		},
	});
	return useCallback(
		(id: number, change: StateChange, options: { failed?: string } = {}) =>
			mutate({ id, change, ...options }),
		[mutate],
	);
}

/** Whether a change to the article's state is on its way to the server. An
    answer loaded meanwhile may predate it, so the reader keeps its copy. */
export function isChangingState(queryClient: QueryClient, id: number) {
	return (
		queryClient.isMutating({
			predicate: (mutation) =>
				mutation.options.scope?.id === "item-state" &&
				(mutation.state.variables as Change | undefined)?.id === id,
		}) > 0
	);
}

/** The server reads or unreads an article's whole story with it: the other
    articles it changed get the same read state in every list and in this
    article's story card. */
export function showStoryChange(
	queryClient: QueryClient,
	id: number,
	{ read, story_changed: changed = [] }: ItemState,
) {
	if (changed.length === 0) return;
	patchItems(queryClient, changed, { read });
	const ids = new Set(changed);
	queryClient.setQueryData<Item>(itemKey(id), (cached) =>
		cached
			? {
					...cached,
					story: cached.story.map((member) =>
						ids.has(member.id) ? { ...member, read } : member,
					),
				}
			: cached,
	);
}
