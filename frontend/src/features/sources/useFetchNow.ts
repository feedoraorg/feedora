// SPDX-License-Identifier: AGPL-3.0-only

import { useMutation } from "@tanstack/react-query";
import { api } from "../../lib/api";
import type { Source } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { showToast } from "../../ui/toasts";
import { toastFailure } from "../status/toastFailure";

/** Fetches the source at once, as Fetch now and Retry now ask. */
export function useFetchNow(source: Source) {
	return useMutation({
		mutationFn: () =>
			api("post", "/api/sources/{source_id}/fetch", {
				path: { source_id: source.id },
			}),
		onSuccess: () =>
			showToast(t("sourceDetails.fetching", { name: source.title })),
		onError: (error) => toastFailure(error, t("sourceDetails.fetchFailed")),
	});
}
