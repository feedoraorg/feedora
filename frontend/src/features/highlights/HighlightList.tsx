// SPDX-License-Identifier: AGPL-3.0-only

import type { Highlight } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { ActionList } from "../../ui/ActionList";
import { Button } from "../../ui/Button";
import { Dialog, DialogActions } from "../../ui/Dialog";
import styles from "./Highlights.module.css";

export type HighlightListProps = {
	/** In reading order. */
	highlights: Highlight[];
	/** Whether the highlight's words are in the text shown. */
	isFound: (highlight: Highlight) => boolean;
	onOpenChange: (isOpen: boolean) => void;
	onGoTo: (highlight: Highlight) => void;
	onRemove: (highlight: Highlight) => void;
};

/** The article's highlights with their notes (⋯ › Highlights): choosing
    one scrolls to it; one no longer in the text can be removed. */
export function HighlightList({
	highlights,
	isFound,
	onOpenChange,
	onGoTo,
	onRemove,
}: HighlightListProps) {
	return (
		<Dialog title={t("highlights.title")} isOpen onOpenChange={onOpenChange}>
			{(close) => (
				<>
					<ActionList
						label={t("highlights.title")}
						items={highlights}
						textOf={(highlight) =>
							[
								highlight.quote,
								highlight.note,
								isFound(highlight) ? null : t("highlights.notFound"),
							]
								.filter(Boolean)
								.join(". ")
						}
						isInert={(highlight) => !isFound(highlight)}
						onAction={(key) => {
							const highlight = highlights.find(({ id }) => id === key);
							if (!highlight || !isFound(highlight)) return;
							close();
							onGoTo(highlight);
						}}
					>
						{(highlight) => (
							<span className={styles.row}>
								<span className={styles.rowQuote}>{highlight.quote}</span>
								{highlight.note && (
									<span className={styles.rowNote}>{highlight.note}</span>
								)}
								{!isFound(highlight) && (
									<span className={styles.lost}>
										<span className={styles.rowNote}>
											{t("highlights.notFound")}
										</span>
										<Button
											variant="secondary"
											onPress={() => onRemove(highlight)}
										>
											{t("highlights.remove")}
										</Button>
									</span>
								)}
							</span>
						)}
					</ActionList>
					<DialogActions>
						<Button onPress={close}>{t("dialog.close")}</Button>
					</DialogActions>
				</>
			)}
		</Dialog>
	);
}
