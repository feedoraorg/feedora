import { useMutation } from "@tanstack/react-query";
import { api } from "../../lib/api";
import type { Source } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { AlertIcon, BanIcon } from "../../ui/icons/icons";
import { showToast } from "../../ui/toasts";
import { isNetworkError } from "../status/status";
import type { DetailsMode } from "./SourceDetails";
import styles from "./SourceNotice.module.css";
import { failingDays, sourceState } from "./sources";
import { useSources } from "./useSources";

export type SourceNoticeProps = {
	source: Source;
	/** Opens the source details on the address form or the confirmation. */
	onOpen: (mode: DetailsMode) => void;
};

/** Above a failing source's articles, its last error and Retry now; above a
    gone one's, Edit URL and Delete. Nothing for the others. */
export function SourceNotice({ source, onOpen }: SourceNoticeProps) {
	const state = sourceState(source, Date.now());
	// A retry, or the next fetch, may fix it.
	useSources({ isWatched: state !== null });
	const retry = useMutation({
		mutationFn: () =>
			api("post", "/api/sources/{source_id}/fetch", {
				path: { source_id: source.id },
			}),
		networkMode: "always",
		onSuccess: () =>
			showToast(t("sourceDetails.fetching", { name: source.title })),
		onError: (error) => {
			if (!isNetworkError(error)) showToast(t("sourceDetails.fetchFailed"));
		},
	});

	if (state === "failing") {
		const days = failingDays(source, Date.now());
		return (
			<section aria-label={t("sourceNotice.label")} className={styles.notice}>
				<AlertIcon />
				<div className={styles.text}>
					<p className={styles.title}>
						{t("sourceNotice.failing", { count: days })}
					</p>
					{source.last_error && (
						<p className={styles.error} dir="auto">
							{source.last_error}
						</p>
					)}
				</div>
				<Button onPress={() => retry.mutate()} isPending={retry.isPending}>
					{t("sourceNotice.retry")}
				</Button>
			</section>
		);
	}
	if (state === "gone") {
		return (
			<section aria-label={t("sourceNotice.label")} className={styles.notice}>
				<BanIcon />
				<div className={styles.text}>
					<p className={styles.title}>{t("sourceNotice.gone")}</p>
				</div>
				<div className={styles.buttons}>
					<Button onPress={() => onOpen("editUrl")}>
						{t("sourceDetails.editUrl")}
					</Button>
					<Button variant="danger" onPress={() => onOpen("delete")}>
						{t("sourceDetails.delete")}
					</Button>
				</div>
			</section>
		);
	}
	return null;
}
