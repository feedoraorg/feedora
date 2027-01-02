// SPDX-License-Identifier: AGPL-3.0-only

import { pollStatus } from "../../app/queryClient";
import { failedChange } from "../../lib/api";
import { t } from "../../lib/i18n";
import { showToast } from "../../ui/toasts";
import { isFeedoraAway } from "../offline/reach";
import { isNetworkError } from "./status";

/** Says what failed. When Feedora can't be reached, the connection banner
    says it instead; when only this request was lost, that the change may not
    have been made, as its answer may be all that was lost. */
export async function toastFailure(
	error: unknown,
	message: string,
): Promise<void> {
	if (!isNetworkError(error)) showToast(failedChange(error, message));
	// Reading offline shows a mark in the banner's place.
	else if (isFeedoraAway()) showToast(t("error.network_error"));
	else if (await pollStatus()) showToast(t("toast.lost"));
}
