// SPDX-License-Identifier: AGPL-3.0-only

import {
	type InfiniteData,
	useMutation,
	useQueryClient,
} from "@tanstack/react-query";
import { type ReactNode, useState, useSyncExternalStore } from "react";
import type { ListChoice, ListView } from "../../app/boot";
import { pollStatus } from "../../app/queryClient";
import { ApiError, api } from "../../lib/api";
import type { ItemPage, MarkedRead } from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";
import { useShortcut } from "../../lib/shortcuts";
import { Button } from "../../ui/Button";
import { Dialog, DialogActions, DialogQuestion } from "../../ui/Dialog";
import { showToast } from "../../ui/toasts";
import type { KeptMarking } from "../offline/markKept";
import { isFeedoraAway, useIsAway } from "../offline/reach";
import { SAVED_SEARCHES_KEY } from "../search/savedSearches";
import { showKeptStatus } from "../status/keptStatus";
import { isNetworkError, STATUS_KEY } from "../status/status";
import { toastFailure } from "../status/toastFailure";
import { useStatus } from "../status/useStatus";
import { TOPICS_KEY } from "../topics/topics";
import { itemsKey, markAllCount, patchItems } from "./items";

export type MarkAllReadProps = {
	view: ListView;
	choice: ListChoice;
	/** The view's name, for the confirmation. */
	name: string;
	/** Whether Shift+A asks too: not while the list is out of sight. */
	hasShortcut: boolean;
	/** Loads the shown list again, from its top. */
	onRefresh: () => void;
};

/** The list Mark all as read was confirmed for, as it was loaded. */
type Loaded = {
	newest: string;
	definition: string | null | undefined;
	refresh: () => void;
};

/** Made on this device alone while Feedora can't be reached, or by it. */
type Marking = MarkedRead | KeptMarking;

const offline = () => import("../offline/markKept");

/** The last marking, which the ⋯ menu of its list undoes once the toast is
    gone: until it is undone, the next one or a reload. */
let last: { list: string; marking: Marking } | null = null;
const listeners = new Set<() => void>();

function setLast(next: typeof last) {
	last = next;
	for (const listener of listeners) listener();
}

function subscribe(listener: () => void) {
	listeners.add(listener);
	return () => listeners.delete(listener);
}

/** Mark all as read: after a confirmation with the count, every unread
    article of the view that arrived up to the shown list's load is marked
    read, with Undo in the toast. Articles that arrived since stay unread.
    Without Feedora, those this device keeps are, and it is told of them later.
    `ask` starts it, from the header's ⋯ menu; `dialog` is the confirmation,
    to render once; `undoLast` undoes this list's last one, if any. */
export function useMarkAllRead({
	view,
	choice,
	name,
	hasShortcut,
	onRefresh,
}: MarkAllReadProps): {
	ask: () => void;
	dialog: ReactNode;
	undoLast: (() => void) | null;
} {
	const queryClient = useQueryClient();
	const all = markAllCount(view, useStatus().data);
	const isAway = useIsAway();
	// Without Feedora: the number this device keeps, counted as it asks.
	const [keptCount, setKeptCount] = useState(0);
	const count = isAway ? keptCount : all;
	const [isOpen, setOpen] = useState(false);
	const list = JSON.stringify(view);
	const undoable = useSyncExternalStore(subscribe, () => last);

	const done = (ids: readonly number[], read: boolean) => {
		patchItems(queryClient, ids, { read });
		void (isFeedoraAway()
			? showKeptStatus(queryClient)
			: queryClient.invalidateQueries({ queryKey: STATUS_KEY }));
	};
	const refresh = { label: t("list.refresh"), onAction: onRefresh };
	const undo = useMutation({
		mutationFn: async (marked: Marking) =>
			"kept" in marked
				? (await offline()).unmarkKept(marked)
				: api("post", "/api/items/mark-unread", { body: marked }),
		onSuccess: ({ ids }, marked) => {
			done(ids, false);
			if (last?.marking === marked) setLast(null);
		},
		onError: async (error) => {
			if (!isNetworkError(error))
				return toastFailure(error, t("list.markAll.undoFailed"));
			await pollStatus();
			showToast(t("toast.lost"), { action: refresh });
		},
	});
	const markAll = useMutation({
		mutationFn: async ({ newest, definition }: Loaded): Promise<Marking> => {
			if (isFeedoraAway()) {
				const { unreadIn, markKept } = await offline();
				return markKept((await unreadIn(view)) ?? []);
			}
			return api("post", "/api/items/mark-read", {
				body: {
					view: view.view,
					id: "id" in view ? view.id : undefined,
					up_to: newest,
					definition,
				},
			});
		},
		onSuccess: (marking) => {
			const { ids } = marking;
			done(ids, true);
			// The count was out of date: others marked them read meanwhile.
			if (ids.length === 0) return showToast(t("list.markAll.none"));
			setLast({ list, marking });
			showToast(plural("list.markAll.done", ids.length), {
				onUndo: () => undo.mutate(marking),
			});
		},
		onError: async (error, { refresh }) => {
			const action = { label: t("list.refresh"), onAction: refresh };
			if (error instanceof ApiError && error.code === "view_changed") {
				void queryClient.invalidateQueries({ queryKey: SAVED_SEARCHES_KEY });
				void queryClient.invalidateQueries({ queryKey: TOPICS_KEY });
				return showToast(error.message, { action });
			}
			if (!isNetworkError(error))
				return toastFailure(error, t("list.markAll.failed"));
			// Only the answer may be lost: said once Feedora is back.
			await pollStatus();
			showToast(t("list.markAll.unsure"), { action });
		},
	});

	const confirm = () => {
		setOpen(false);
		// The newest article when the list the user sees loaded, in either
		// direction.
		const page = queryClient.getQueryData<InfiniteData<ItemPage>>(
			itemsKey(view, choice),
		)?.pages[0];
		if (page?.newest)
			markAll.mutate({
				newest: page.newest,
				definition: page.definition,
				refresh: onRefresh,
			});
		else showToast(t("list.markAll.none"));
	};

	const ask = async () => {
		if (markAll.isPending) return;
		if (isAway) {
			const kept = await offline()
				.then(({ unreadIn }) => unreadIn(view))
				.catch(() => undefined);
			if (!kept) return showToast(t("offline.notKept"));
			setKeptCount(kept.length);
			if (kept.length > 0) return setOpen(true);
			return showToast(t("list.markAll.none"));
		}
		if (count === 0) showToast(t("list.markAll.none"));
		else setOpen(true);
	};
	useShortcut("markAllRead", hasShortcut ? () => void ask() : null);

	return {
		ask: () => void ask(),
		undoLast:
			undoable?.list === list
				? () =>
						// Its rows may have left the list since.
						undo.mutate(undoable.marking, { onSuccess: onRefresh })
				: null,
		dialog: (
			<Dialog
				title={t("list.markAll.title")}
				role="alertdialog"
				isOpen={isOpen}
				onOpenChange={setOpen}
			>
				{(close) => (
					<>
						<DialogQuestion>
							{plural("list.markAll", count, { view: name })}
						</DialogQuestion>
						<DialogActions>
							<Button onPress={close}>{t("list.markAll.cancel")}</Button>
							<Button variant="primary" onPress={confirm} autoFocus>
								{t("list.markAll.confirm")}
							</Button>
						</DialogActions>
					</>
				)}
			</Dialog>
		),
	};
}
