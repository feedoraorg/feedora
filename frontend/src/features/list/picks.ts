// SPDX-License-Identifier: AGPL-3.0-only

import { useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";
import { onRequestError } from "../../app/queryClient";
import { api } from "../../lib/api";
import { t } from "../../lib/i18n";
import { showToast } from "../../ui/toasts";
import { STATUS_KEY } from "../status/status";
import { toastFailure } from "../status/toastFailure";
import { patchItems } from "./items";
import { useChangeState } from "./state";

/** Picks or unpicks an article for the next digest (product §8), with a
    toast to undo it, as a swipe's star. */
export function usePick() {
	const changeState = useChangeState();
	return useCallback(
		(id: number, picked: boolean) => {
			changeState(id, { picked });
			showToast(t(picked ? "pick.picked" : "pick.unpicked"), {
				onUndo: () => changeState(id, { picked: !picked }),
			});
		},
		[changeState],
	);
}

/** Clear picks: Picked is emptied at once, with a toast to pick them all
    again, each at its own time, so Picked keeps its order. */
export function useClearPicks() {
	const queryClient = useQueryClient();
	return useCallback(async () => {
		const failed = (error: unknown) => {
			onRequestError(error);
			toastFailure(error, t("item.changeFailed"));
		};
		try {
			const { picks } = await api("post", "/api/items/clear-picks");
			patchItems(
				queryClient,
				picks.map(({ id }) => id),
				{ picked: false },
			);
			void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
			showToast(t("pick.cleared"), {
				onUndo: async () => {
					try {
						const { ids } = await api("post", "/api/items/restore-picks", {
							body: { picks },
						});
						patchItems(queryClient, ids, { picked: true });
						void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
					} catch (error) {
						failed(error);
					}
				},
			});
		} catch (error) {
			failed(error);
		}
	}, [queryClient]);
}
