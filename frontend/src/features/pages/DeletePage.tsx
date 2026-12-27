// SPDX-License-Identifier: AGPL-3.0-only

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "../../lib/api";
import type { Item } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Dialog, DialogActions, DialogQuestion } from "../../ui/Dialog";
import { showToast } from "../../ui/toasts";
import { ITEMS_KEY, itemKey } from "../list/items";
import { SAVED_SEARCHES_KEY } from "../search/savedSearches";
import { SOURCE_STATS_KEY } from "../sources/sourceStats";
import { SOURCES_KEY } from "../sources/sources";
import { STATUS_KEY } from "../status/status";
import { toastFailure } from "../status/toastFailure";

/** The confirmation of Delete saved page, saying whether the article goes or
    stays in another source; once deleted, `onDeleted` closes the reader. */
export function DeletePage({
	item,
	staysIn,
	onClose,
	onDeleted,
}: {
	item: Item;
	staysIn: string | null;
	onClose: () => void;
	onDeleted: () => void;
}) {
	const queryClient = useQueryClient();
	const deleted = () => {
		onDeleted();
		showToast(t("pages.deleted"));
		if (staysIn === null) {
			// Gone: Forward to it finds nothing rather than the cached copy.
			queryClient.removeQueries({ queryKey: itemKey(item.id) });
		} else {
			void queryClient.invalidateQueries({ queryKey: itemKey(item.id) });
		}
		// It leaves Saved pages' list and counts, and every list and saved
		// search if it was only there.
		for (const queryKey of [
			ITEMS_KEY,
			SOURCES_KEY,
			STATUS_KEY,
			SOURCE_STATS_KEY,
			SAVED_SEARCHES_KEY,
		]) {
			void queryClient.invalidateQueries({ queryKey });
		}
	};
	const remove = useMutation({
		mutationFn: () =>
			api("delete", "/api/pages/{item_id}", { path: { item_id: item.id } }),
		onSuccess: deleted,
		onError: (error) => {
			// Already deleted, as from another tab.
			if (error instanceof ApiError && error.status === 404) deleted();
			// The banner shows a lost connection.
			else toastFailure(error, t("pages.deleteFailed"));
		},
	});

	return (
		<Dialog
			title={t("pages.delete.title")}
			role="alertdialog"
			isOpen
			onOpenChange={(isOpen) => isOpen || onClose()}
		>
			{(close) => (
				<>
					<DialogQuestion>
						{staysIn === null
							? t("pages.delete.only")
							: t("pages.delete.staysIn", { name: staysIn })}
					</DialogQuestion>
					<DialogActions>
						<Button onPress={close} isDisabled={remove.isPending}>
							{t("dialog.cancel")}
						</Button>
						<Button
							variant="danger"
							onPress={() => remove.mutate()}
							isPending={remove.isPending}
						>
							{t("pages.delete.confirm")}
						</Button>
					</DialogActions>
				</>
			)}
		</Dialog>
	);
}
