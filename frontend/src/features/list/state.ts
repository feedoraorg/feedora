// SPDX-License-Identifier: AGPL-3.0-only

import {
	type InfiniteData,
	type Mutation,
	type QueryClient,
	useMutation,
	useQueryClient,
} from "@tanstack/react-query";
import { useCallback } from "react";
import { pollStatus } from "../../app/queryClient";
import { api } from "../../lib/api";
import type {
	Item,
	ItemPage,
	ItemState,
	StateChange,
} from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { showToast } from "../../ui/toasts";
import { isOfflineOn } from "../offline/device";
import { showKeptStatus } from "../status/keptStatus";
import { isNetworkError, retryDelay, STATUS_KEY } from "../status/status";
import { toastFailure } from "../status/toastFailure";
import {
	addChange,
	type Changes,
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
	const row = rowOf(queryClient, id);
	return row && { read: row.read, starred: row.starred, picked: row.picked };
}

/** When the article arrived, which tells it from another with its id after a
    backup was restored. */
const firstSeenOf = (queryClient: QueryClient, id: number) =>
	(queryClient.getQueryData<Item>(itemKey(id)) ?? rowOf(queryClient, id))
		?.first_seen_at;

/** The article's row in a loaded list. */
function rowOf(queryClient: QueryClient, id: number) {
	for (const [, data] of queryClient.getQueriesData<InfiniteData<ItemPage>>({
		queryKey: ITEMS_KEY,
	})) {
		for (const page of data?.pages ?? []) {
			const row = page.items.find((i) => i.id === id);
			if (row) return row;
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

const isMade = (patch: ItemPatch, now: KnownState) =>
	(Object.keys(patch) as (keyof ItemPatch)[]).every(
		// A list's row doesn't know its feedback.
		(key) => now[key] === undefined || now[key] === patch[key],
	);

type Change = {
	id: number;
	change: StateChange;
	/** The toast when the change fails, if not the generic one. */
	failed?: string;
	/** Given the article's state once the server has changed it. */
	onSaved?: (state: ItemState) => void;
	/** Kept on this device first, where it reads offline (keepChange). */
	kept?: Promise<string | null>;
};

/** Keeps the change on this device until the server answers for it; resolves
    to its id there, or to null where there is no offline reading or no room
    for it. */
async function keepChange(
	queryClient: QueryClient,
	id: number,
	change: StateChange,
): Promise<string | null> {
	const first_seen_at = firstSeenOf(queryClient, id);
	if (!isOfflineOn() || !first_seen_at) return null;
	try {
		const { keepChanges } = await import("../offline/changes");
		const [kept] = await keepChanges([{ id, first_seen_at }], {
			state: change,
		});
		return kept ?? null;
	} catch {
		return null;
	}
}

/** Changes an article's state: shown at once everywhere it is loaded. Changes
    reach the server one at a time, in order; the counts are read once the last
    one is answered, which none waits for.
    With offline reading, a change is kept on this device first, and stays
    there until the server answers (offline/changes.ts). Without it, a change
    the server refuses is rolled back with a toast, and one a lost connection
    stops is rolled back too, its banner in place of the toast unless only this
    request was lost. After such a failure the article's state is read again
    (readStateAgain). */
export function useChangeState() {
	const queryClient = useQueryClient();
	const { mutate } = useMutation({
		mutationFn: async ({
			id,
			change,
			kept,
		}: Change): Promise<ItemState | null> => {
			const keptId = await kept;
			if (keptId)
				return (await import("../offline/changes")).sendChange(keptId);
			return api("put", "/api/items/{item_id}/state", {
				path: { item_id: id },
				body: change,
				// The next changes wait for it.
				isQuick: true,
			});
		},
		scope: { id: CHANGES },
		onMutate: ({ id, change }) => {
			made++;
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
			const message = failed ?? t("item.changeFailed");
			const reading = readStateAgain(queryClient, id);
			if (!isNetworkError(error) || !context)
				return void toastFailure(error, message);
			// Said once the state is read again: the change may have been made.
			void Promise.all([pollStatus(), reading]).then(([hadNoBanner]) => {
				const now = knownState(queryClient, id);
				if (hadNoBanner && now && !isMade(context.patch, now))
					showToast(message);
			});
		},
		onSuccess: (state, variables) => {
			// It waits for Feedora: the counts are this device's.
			if (!state) return void showKeptStatus(queryClient);
			const { id, onSaved } = variables;
			onSaved?.(state);
			showAnswer(queryClient, id, state, variables);
			// The unread, starred and picked counts, after a burst's last change.
			if (queryClient.isMutating({ predicate: isChange }) === 1)
				void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
		},
	});
	return useCallback(
		(
			id: number,
			change: StateChange,
			options: Pick<Change, "failed" | "onSaved"> = {},
		) =>
			mutate({
				id,
				change,
				...options,
				// At once: changes before it may still be on their way.
				kept: keepChange(queryClient, id, change),
			}),
		[mutate, queryClient],
	);
}

// The scope of the changes above, sent one at a time.
const CHANGES = "item-state";
const isChange = (mutation: Mutation<unknown, Error, unknown, unknown>) =>
	mutation.options.scope?.id === CHANGES;

/** The changes on their way to the server, in order, but for `except`. */
function pendingChanges(queryClient: QueryClient, except?: Change) {
	return queryClient
		.getMutationCache()
		.findAll({ status: "pending", predicate: isChange })
		.flatMap(({ state }) => {
			const change = state.variables as Change;
			const context = state.context as { patch: ItemPatch } | undefined;
			return context && change !== except
				? [{ id: change.id, patch: context.patch }]
				: [];
		});
}

/** Shows a change's answer wherever the article is loaded. */
export function showAnswer(
	queryClient: QueryClient,
	id: number,
	state: ItemState,
	answered?: Change,
) {
	patchItem(queryClient, id, settledState(queryClient, id, state, answered));
	showStoryChange(queryClient, id, state);
}

/** The article's state as a change's answer gives it, another device's
    changes included, but for what later changes of it have set. */
function settledState(
	queryClient: QueryClient,
	item: number,
	{ read, starred, picked, feedback }: ItemState,
	answered?: Change,
): ItemPatch {
	const state: ItemPatch = { read, starred, picked, feedback };
	for (const { id, patch } of pendingChanges(queryClient, answered)) {
		if (id !== item) continue;
		for (const key of Object.keys(patch) as (keyof ItemPatch)[])
			delete state[key];
	}
	return state;
}

/** The changes on their way as a load begins (loadOverChanges). */
export function changesNow(queryClient: QueryClient): Changes {
	const changes: Changes = new Map();
	for (const { id, patch } of pendingChanges(queryClient))
		addChange(changes, [id], patch);
	return changes;
}

// How many changes were made: one made while a state is read makes the
// answer too old.
let made = 0;

/** Resolves once every article state change sent has had its answer. */
export function changesSent(queryClient: QueryClient): Promise<void> {
	const filters = { predicate: isChange };
	return new Promise((resolve) => {
		if (queryClient.isMutating(filters) === 0) return resolve();
		const stop = queryClient.getMutationCache().subscribe(() => {
			if (queryClient.isMutating(filters) > 0) return;
			stop();
			resolve();
		});
	});
}

const readings = new Map<number, Promise<void>>();

/** After a failed change, whose answer may be all that was lost: once Feedora
    answers and no change is on its way, sets the article's state, and its
    story's, as the server has them wherever they are loaded. No list is
    loaded again, so no row moves, and the change isn't sent again. */
export function readStateAgain(
	queryClient: QueryClient,
	id: number,
): Promise<void> {
	const reading =
		readings.get(id) ??
		readState(queryClient, id).finally(() => readings.delete(id));
	readings.set(id, reading);
	return reading;
}

async function readState(queryClient: QueryClient, id: number) {
	for (let failures = 0; ; ) {
		await pollStatus();
		await changesSent(queryClient);
		const before = made;
		try {
			const item = await api("get", "/api/items/{item_id}", {
				path: { item_id: id },
			});
			if (made !== before) continue;
			const { read, starred, picked, feedback, story } = item;
			patchItem(queryClient, id, { read, starred, picked, feedback });
			for (const isRead of [true, false]) {
				const members = story.filter((member) => member.read === isRead);
				const story_changed = members.map((member) => member.id);
				showStoryChange(queryClient, id, {
					...item,
					read: isRead,
					story_changed,
				});
			}
			return;
		} catch (error) {
			// Gone, or refused: the next load says so.
			if (!isNetworkError(error)) return;
			const wait = retryDelay(failures++);
			await new Promise((resolve) => setTimeout(resolve, wait));
		}
	}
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
