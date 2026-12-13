import type { Highlight } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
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
					<ul className={styles.list}>
						{highlights.map((highlight) => {
							const text = (
								<span className={styles.row}>
									<span className={styles.rowQuote}>{highlight.quote}</span>
									{highlight.note && (
										<span className={styles.rowNote}>{highlight.note}</span>
									)}
								</span>
							);
							return (
								<li key={highlight.id}>
									{isFound(highlight) ? (
										<Button
											variant="quiet"
											onPress={() => {
												close();
												onGoTo(highlight);
											}}
										>
											{text}
										</Button>
									) : (
										<div className={styles.lost}>
											{text}
											<span className={styles.rowNote}>
												{t("highlights.notFound")}
											</span>
											<Button
												variant="secondary"
												onPress={() => onRemove(highlight)}
											>
												{t("highlights.remove")}
											</Button>
										</div>
									)}
								</li>
							);
						})}
					</ul>
					<DialogActions>
						<Button onPress={close}>{t("dialog.close")}</Button>
					</DialogActions>
				</>
			)}
		</Dialog>
	);
}
