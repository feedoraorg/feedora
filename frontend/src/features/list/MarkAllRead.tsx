import {
	type InfiniteData,
	useMutation,
	useQueryClient,
} from "@tanstack/react-query";
import { useState } from "react";
import type { ListChoice, ListView } from "../../app/boot";
import { api } from "../../lib/api";
import type { ItemPage } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { useShortcut } from "../../lib/shortcuts";
import { Button } from "../../ui/Button";
import { Dialog, DialogActions } from "../../ui/Dialog";
import { IconButton } from "../../ui/IconButton";
import { CheckCheckIcon } from "../../ui/icons/icons";
import { showToast } from "../../ui/toasts";
import { isNetworkError, STATUS_KEY } from "../status/status";
import { useStatus } from "../status/useStatus";
import { itemsKey, markAllCount, patchItems } from "./items";

export type MarkAllReadProps = {
	view: ListView;
	choice: ListChoice;
	/** The view's name, for the confirmation. */
	name: string;
	/** Whether Shift+A asks too: not while the list is out of sight. */
	hasShortcut: boolean;
};

/** Mark all as read: after a confirmation with the count, every unread
    article of the view that arrived up to the shown list's load is marked
    read, with Undo in the toast. Articles that arrived since stay unread. */
export function MarkAllRead({
	view,
	choice,
	name,
	hasShortcut,
}: MarkAllReadProps) {
	const queryClient = useQueryClient();
	const count = markAllCount(view, useStatus().data);
	const [isOpen, setOpen] = useState(false);

	const done = (ids: readonly number[], read: boolean) => {
		patchItems(queryClient, ids, { read });
		void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
	};
	const failed = (message: string) => (error: unknown) => {
		// A lost connection shows its banner instead.
		if (!isNetworkError(error)) showToast(message);
	};
	const undo = useMutation({
		mutationFn: (ids: number[]) =>
			api("post", "/api/items/mark-unread", { body: { ids } }),
		networkMode: "always",
		onSuccess: ({ ids }) => done(ids, false),
		onError: failed(t("list.markAll.undoFailed")),
	});
	const markAll = useMutation({
		mutationFn: (upTo: string) =>
			api("post", "/api/items/mark-read", {
				body: {
					view: view.view,
					id: view.view === "source" ? view.id : undefined,
					up_to: upTo,
				},
			}),
		networkMode: "always",
		onSuccess: ({ ids }) => {
			done(ids, true);
			// The count was out of date: others marked them read meanwhile.
			if (ids.length === 0) return showToast(t("list.markAll.none"));
			showToast(
				ids.length === 1
					? t("list.markAll.done.one")
					: t("list.markAll.done.many", { count: ids.length }),
				{ onUndo: () => undo.mutate(ids) },
			);
		},
		onError: failed(t("list.markAll.failed")),
	});

	const confirm = () => {
		setOpen(false);
		// The newest article when the list the user sees loaded, in either
		// direction.
		const newest = queryClient.getQueryData<InfiniteData<ItemPage>>(
			itemsKey(view, choice),
		)?.pages[0]?.newest;
		if (newest) markAll.mutate(newest);
		else showToast(t("list.markAll.none"));
	};

	const ask = () => {
		if (markAll.isPending) return;
		if (count === 0) showToast(t("list.markAll.none"));
		else setOpen(true);
	};
	useShortcut("markAllRead", hasShortcut ? ask : null);

	return (
		<>
			<IconButton
				label={t("list.markAll")}
				icon={<CheckCheckIcon />}
				shortcut="markAllRead"
				// Never disabled: the button would lose the focus that the
				// dialog gives back to it once the count drops to 0.
				onPress={ask}
			/>
			<Dialog
				title={t("list.markAll.title")}
				role="alertdialog"
				isOpen={isOpen}
				onOpenChange={setOpen}
			>
				{(close) => (
					<>
						<p>
							{count === 1
								? t("list.markAll.one", { view: name })
								: t("list.markAll.many", { count, view: name })}
						</p>
						<DialogActions>
							<Button onPress={close}>{t("list.markAll.cancel")}</Button>
							<Button variant="primary" onPress={confirm} autoFocus>
								{t("list.markAll.confirm")}
							</Button>
						</DialogActions>
					</>
				)}
			</Dialog>
		</>
	);
}
