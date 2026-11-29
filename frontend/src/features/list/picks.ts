import { useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";
import { api } from "../../lib/api";
import { t } from "../../lib/i18n";
import { showToast } from "../../ui/toasts";
import { isNetworkError, STATUS_KEY } from "../status/status";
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
    again. */
export function useClearPicks() {
	const queryClient = useQueryClient();
	const changeState = useChangeState();
	return useCallback(async () => {
		try {
			const { ids } = await api("post", "/api/items/clear-picks");
			patchItems(queryClient, ids, { picked: false });
			void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
			showToast(t("pick.cleared"), {
				onUndo: () => {
					for (const id of ids) changeState(id, { picked: true });
				},
			});
		} catch (error) {
			if (!isNetworkError(error)) showToast(t("item.changeFailed"));
		}
	}, [queryClient, changeState]);
}
