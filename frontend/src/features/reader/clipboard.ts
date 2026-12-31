// SPDX-License-Identifier: AGPL-3.0-only

import { t } from "../../lib/i18n";
import { showToast } from "../../ui/toasts";

/** Copies `text`, then shows `done` as a toast when given. A failure always
    shows "Couldn't copy", and why over http: the clipboard needs https (or
    localhost). Resolves to whether it copied. */
export async function copyText(text: string, done?: string): Promise<boolean> {
	try {
		if (!navigator.clipboard) throw new Error("no clipboard");
		await navigator.clipboard.writeText(text);
	} catch {
		showToast(
			t(isSecureContext ? "reader.copyFailed" : "reader.copyNeedsHttps"),
		);
		return false;
	}
	if (done) showToast(done);
	return true;
}
