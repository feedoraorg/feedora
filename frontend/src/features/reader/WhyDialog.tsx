// SPDX-License-Identifier: AGPL-3.0-only

import { useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";
import type { Reason } from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Dialog, DialogActions } from "../../ui/Dialog";
import styles from "./WhyDialog.module.css";

export type WhyDialogProps = {
	itemId: number;
	isOpen: boolean;
	onOpenChange: (isOpen: boolean) => void;
};

/** Why this article? (product §7): the top reasons of the article's rank in
    plain words, from `GET /api/items/{id}/why`, asked each time it opens.
    The score is never shown. */
export function WhyDialog({ itemId, isOpen, onOpenChange }: WhyDialogProps) {
	return (
		<Dialog title={t("why.title")} isOpen={isOpen} onOpenChange={onOpenChange}>
			{(close) => (
				<>
					<Reasons itemId={itemId} />
					<DialogActions>
						<Button variant="primary" onPress={close}>
							{t("dialog.close")}
						</Button>
					</DialogActions>
				</>
			)}
		</Dialog>
	);
}

/** Mounted only while the dialog is open, so each opening asks again and
    never shows the last answer meanwhile: the ranking changes with every
    👍/👎 and retrain. */
function Reasons({ itemId }: { itemId: number }) {
	const why = useQuery({
		queryKey: ["why", itemId],
		queryFn: ({ signal }) =>
			api("get", "/api/items/{item_id}/why", {
				signal,
				path: { item_id: itemId },
			}),
		gcTime: 0,
	});
	if (why.isError) return <p role="alert">{why.error.message}</p>;
	if (!why.data) return <p>{t("why.loading")}</p>;
	if (!why.data.reasons.length) return <p>{t("why.none")}</p>;
	return (
		<ul className={styles.reasons}>
			{why.data.reasons.map((reason) => (
				<li key={key(reason)}>
					{sentence(reason)}
					{reason.articles?.length ? (
						<ul className={styles.articles}>
							{reason.articles.map((article) => (
								<li key={article.id} dir="auto">
									{article.title}
								</li>
							))}
						</ul>
					) : null}
				</li>
			))}
		</ul>
	);
}

function key(reason: Reason): string {
	const id = reason.topic?.id ?? reason.source?.id ?? "";
	return `${reason.kind}${id}`;
}

/** The reason in plain words. */
export function sentence(reason: Reason): string {
	const articles = reason.articles?.length ?? 0;
	switch (reason.kind) {
		case "topic":
			return t(reason.raises ? "why.topic.raises" : "why.topic.lowers", {
				topic: reason.topic?.name ?? "",
			});
		case "source":
			return t(reason.raises ? "why.source.raises" : "why.source.lowers", {
				source: reason.source?.title ?? "",
			});
		case "title_only":
			return t(reason.raises ? "why.titleOnly.raises" : "why.titleOnly.lowers");
		case "content":
			// No labeled article of that sign left to name.
			if (!articles) {
				return t(
					reason.raises ? "why.content.raises.none" : "why.content.lowers.none",
				);
			}
			// It raises by what was read or asked about too, and lowers by 👎 alone.
			return plural(
				reason.raises ? "why.content.raises" : "why.disliked",
				articles,
			);
		case "liked":
			return plural("why.liked", articles);
		case "disliked":
			return plural("why.disliked", articles);
	}
}
