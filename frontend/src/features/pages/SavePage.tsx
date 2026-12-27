// SPDX-License-Identifier: AGPL-3.0-only

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { goBack } from "../../app/router";
import { ApiError } from "../../lib/api";
import { IS_DEMO } from "../../lib/demo";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { showToast } from "../../ui/toasts";
import { toSignIn } from "../auth/signIn";
import styles from "./SavePage.module.css";
import { openSaved, savePage } from "./saved";

/** `/save`, opened by the share target and the bookmarklet: the shared
    address and a Save button. Nothing is saved until it is pressed, so a link
    that opens this page can't add articles. */
export function SavePage({ url }: { url: string | null }) {
	const queryClient = useQueryClient();
	const [isSaving, setSaving] = useState(false);
	const [error, setError] = useState<string | null>(null);
	const cancel = () => goBack({ view: "stream", itemId: null });

	if (url === null) {
		return (
			<div className={styles.page}>
				<p className={styles.help}>{t("savePage.noUrl")}</p>
				<div className={styles.actions}>
					<Button onPress={cancel}>{t("savePage.toStream")}</Button>
				</div>
			</div>
		);
	}

	const save = async () => {
		setSaving(true);
		setError(null);
		try {
			const saved = await savePage(queryClient, url);
			showToast(t(saved.known ? "pages.known" : "pages.saved"));
			// The article in place of this page: Back doesn't offer to save again.
			openSaved(saved, { replace: true });
		} catch (failure) {
			toSignIn(failure);
			setError(
				failure instanceof ApiError ? failure.message : t("error.unknown"),
			);
			setSaving(false);
		}
	};

	return (
		<div className={styles.page}>
			<p className={styles.help}>{t("savePage.help")}</p>
			<p className={styles.url} dir="ltr">
				{url}
			</p>
			{error && (
				<p role="alert" className={styles.error}>
					{error}
				</p>
			)}
			<div className={styles.actions}>
				<Button onPress={cancel} isDisabled={isSaving}>
					{t("dialog.cancel")}
				</Button>
				<Button
					variant="primary"
					isDisabled={IS_DEMO}
					isPending={isSaving}
					onPress={save}
				>
					{t("savePage.save")}
				</Button>
			</div>
		</div>
	);
}
