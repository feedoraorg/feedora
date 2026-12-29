// SPDX-License-Identifier: AGPL-3.0-only

import { type RefObject, useEffect } from "react";
import type { Highlight } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { ActionList } from "../../ui/ActionList";
import { Button } from "../../ui/Button";
import { Dialog, DialogActions } from "../../ui/Dialog";
import { IconButton } from "../../ui/IconButton";
import { EllipsisIcon } from "../../ui/icons/icons";
import { Menu, MenuItem, MenuTrigger } from "../../ui/Menu";
import styles from "./Highlights.module.css";

export type HighlightListProps = {
	/** Around the rows. */
	ref: RefObject<HTMLDivElement | null>;
	/** In reading order. */
	highlights: Highlight[];
	/** Whether the highlight's words are in the text shown. */
	isFound: (highlight: Highlight) => boolean;
	onOpenChange: (isOpen: boolean) => void;
	onGoTo: (highlight: Highlight) => void;
	onNote: (highlight: Highlight) => void;
	onCopy: (highlight: Highlight) => void;
	onRemove: (highlight: Highlight) => void;
};

/** Gives the focus back to the row that last had it, when it is on none of
    the list's: React Aria leaves it on the dialog, or nowhere. */
export function focusRow(list: HTMLElement) {
	const active = document.activeElement;
	if (active !== document.body && active !== list.closest("[role='dialog']"))
		return;
	list.querySelector<HTMLElement>("[role='grid']")?.focus();
}

/** The article's highlights with their notes (⋯ › Highlights): choosing
    one scrolls to it, unless it is no longer in the text. Each row's ⋯ has
    what the bar of the painted highlight does, for a keyboard or a screen
    reader, which can't click it. */
export function HighlightList({
	ref,
	highlights,
	isFound,
	onOpenChange,
	onGoTo,
	onNote,
	onCopy,
	onRemove,
}: HighlightListProps) {
	// A row that had the focus may go once it no longer does, as its question
	// closes: React Aria then moves it to no other row.
	const count = highlights.length;
	// biome-ignore lint/correctness/useExhaustiveDependencies: as a row goes
	useEffect(
		() => () => {
			requestAnimationFrame(() => {
				if (ref.current) focusRow(ref.current);
			});
		},
		[count, ref],
	);
	return (
		<Dialog title={t("highlights.title")} isOpen onOpenChange={onOpenChange}>
			{(close) => (
				<>
					<div ref={ref}>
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
								<span className={styles.listed}>
									<span className={styles.row}>
										<span className={styles.rowQuote}>{highlight.quote}</span>
										{highlight.note && (
											<span className={styles.rowNote}>{highlight.note}</span>
										)}
										{!isFound(highlight) && (
											<span className={styles.rowNote}>
												{t("highlights.notFound")}
											</span>
										)}
									</span>
									<MenuTrigger>
										<IconButton
											label={t("reader.more")}
											icon={<EllipsisIcon />}
										/>
										<Menu>
											<MenuItem onAction={() => onNote(highlight)}>
												{t("highlights.note")}
											</MenuItem>
											<MenuItem onAction={() => onCopy(highlight)}>
												{t("reader.copy")}
											</MenuItem>
											<MenuItem onAction={() => onRemove(highlight)}>
												{t("highlights.remove")}
											</MenuItem>
										</Menu>
									</MenuTrigger>
								</span>
							)}
						</ActionList>
					</div>
					<DialogActions>
						<Button onPress={close}>{t("dialog.close")}</Button>
					</DialogActions>
				</>
			)}
		</Dialog>
	);
}
