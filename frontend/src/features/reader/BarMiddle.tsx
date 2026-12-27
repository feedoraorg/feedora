// SPDX-License-Identifier: AGPL-3.0-only

import type { ReactNode, RefObject } from "react";
import type { FocusMode } from "../../app/focusMode";
import { plural, t } from "../../lib/i18n";
import { scrollToTop } from "../../lib/scroll";
import { PlainButton } from "../../ui/Button";
import { IconButton } from "../../ui/IconButton";
import { MaximizeIcon, MinimizeIcon } from "../../ui/icons/icons";
import styles from "./Reader.module.css";

/** Focus, first in a wide screen's reader bar (product §5). */
export function FocusButton({ focus }: { focus: FocusMode }) {
	return (
		<IconButton
			label={t(focus.isFocused ? "reader.leaveFocus" : "reader.focus")}
			icon={focus.isFocused ? <MinimizeIcon /> : <MaximizeIcon />}
			shortcut="focus"
			onPress={focus.toggle}
			data-focus-mode=""
		/>
	);
}

/** "12 left": the unread articles left in `view`, quietly: what changes it
    already announces itself. */
export function UnreadLeft({ left, view }: { left: number; view: string }) {
	const label =
		left === 0
			? t("reader.left.label.none", { view })
			: plural("reader.left.label", left, { view });
	return (
		<span className={styles.left}>
			<span aria-hidden="true">
				{left === 0 ? t("reader.left.none") : plural("reader.left", left)}
			</span>
			<span className={styles.hiddenLabel}>{label}</span>
		</span>
	);
}

/** A reader bar's title area: `left` ("12 left"), and in its place the
    title once the page's own one (Reader.module.css' `.title` timeline)
    scrolls under the bar; pressing it scrolls `pane` back to the top. */
export function BarMiddle({
	left,
	title,
	lang,
	pane,
}: {
	left: ReactNode;
	title: string;
	lang?: string;
	pane: RefObject<HTMLElement | null>;
}) {
	return (
		<span className={styles.barMiddle}>
			{left}
			<PlainButton
				className={styles.barTitle}
				aria-label={t("reader.toTop", { title })}
				onPress={() => scrollToTop(pane.current)}
			>
				<span lang={lang} dir="auto">
					{title}
				</span>
			</PlainButton>
		</span>
	);
}
