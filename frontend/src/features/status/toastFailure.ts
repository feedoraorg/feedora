// SPDX-License-Identifier: AGPL-3.0-only

import { failedChange } from "../../lib/api";
import { showToast } from "../../ui/toasts";
import { isNetworkError } from "./status";

/** Says what failed. When Feedora can't be reached, the connection banner
    says it instead. */
export function toastFailure(error: unknown, message: string): void {
	if (!isNetworkError(error)) showToast(failedChange(error, message));
}
