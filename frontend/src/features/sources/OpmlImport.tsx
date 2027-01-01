// SPDX-License-Identifier: AGPL-3.0-only

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useLocale } from "react-aria-components";
import { ApiError, api, problemMessage } from "../../lib/api";
import type { ImportSummary } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Dialog, DialogActions } from "../../ui/Dialog";
import { FileButton } from "../../ui/FileButton";
import { showToast } from "../../ui/toasts";
import { CATEGORIES_KEY } from "../categories/categories";
import { isNetworkError, STATUS_KEY } from "../status/status";
import styles from "./OpmlImport.module.css";
import { opmlText } from "./opmlText";
import { SOURCES_KEY } from "./sources";

/** Import OPML: picks a file, adds its feeds as if each was pasted, then shows
    what was added, skipped and failed. */
export function ImportOpmlButton({
	onImported,
}: {
	onImported?: (summary: ImportSummary) => void;
}) {
	const queryClient = useQueryClient();
	const { locale } = useLocale();
	const count = (figure: number) => figure.toLocaleString(locale);
	const [summary, setSummary] = useState<ImportSummary | null>(null);
	const importing = useMutation({
		mutationFn: async (file: File) => {
			const opml = await file
				.arrayBuffer()
				.then((bytes) => opmlText(new Uint8Array(bytes)))
				.catch(() => {
					throw new ApiError(0, "unreadable", t("opml.unreadable"));
				});
			return api("post", "/api/opml", { body: { opml } });
		},
		onSuccess: (summary) => {
			setSummary(summary);
			onImported?.(summary);
			if (summary.added.length > 0) {
				void queryClient.invalidateQueries({ queryKey: SOURCES_KEY });
				void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
				// Made from the file's folders.
				void queryClient.invalidateQueries({ queryKey: CATEGORIES_KEY });
			}
		},
		onError: (error) => {
			// A lost connection shows its banner instead. A proxy may give up
			// on a long import that the server still completes.
			if (isNetworkError(error)) {
				void queryClient.invalidateQueries({ queryKey: SOURCES_KEY });
				void queryClient.invalidateQueries({ queryKey: CATEGORIES_KEY });
			} else {
				showToast(error.message);
			}
		},
	});
	return (
		<>
			<FileButton
				isPending={importing.isPending}
				onSelect={(file) => {
					if (!importing.isPending) importing.mutate(file);
				}}
			>
				{t("opml.import")}
			</FileButton>
			<Dialog
				title={t("opml.summary")}
				isOpen={summary !== null}
				onOpenChange={(isOpen) => {
					if (!isOpen) setSummary(null);
				}}
			>
				{(close) =>
					summary && (
						<>
							<dl className={styles.counts}>
								<dt>{t("opml.added")}</dt>
								<dd>{count(summary.added.length)}</dd>
								<dt>{t("opml.skipped")}</dt>
								<dd>{count(summary.skipped)}</dd>
								<dt>{t("opml.failed")}</dt>
								<dd>{count(summary.failed.length)}</dd>
							</dl>
							{summary.failed.length > 0 && (
								<ul className={styles.failed}>
									{summary.failed.map((failure, index) => (
										// Two URLs can look the same once masked.
										// biome-ignore lint/suspicious/noArrayIndexKey: the list never changes
										<li key={index}>
											<span className={styles.url} dir="ltr">
												{failure.url}
											</span>
											<span>
												{problemMessage(
													failure.code,
													failure.detail,
													null,
													failure.site,
												)}
											</span>
										</li>
									))}
								</ul>
							)}
							<DialogActions>
								<Button variant="primary" onPress={close}>
									{t("dialog.close")}
								</Button>
							</DialogActions>
						</>
					)
				}
			</Dialog>
		</>
	);
}
