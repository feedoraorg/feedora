// SPDX-License-Identifier: AGPL-3.0-only

import { useEffect, useRef, useState } from "react";
import { t } from "../lib/i18n";
import { backToTopShown, SCROLL_SLOP, scrollToTop } from "../lib/scroll";
import styles from "./BackToTop.module.css";
import { IconButton } from "./IconButton";
import { ChevronUpIcon } from "./icons/icons";

/** Back to the top (product §5), the last child of the pane it scrolls (a
    list, an open digest or the reader): it shows at the pane's bottom end as
    soon as the pane is scrolled back up, and moves the focus to the pane's
    first heading. */
export function BackToTop() {
	const anchor = useRef<HTMLDivElement>(null);
	const [isShown, setShown] = useState(false);
	useEffect(() => {
		const pane = anchor.current?.parentElement;
		if (!pane) return;
		// Where the last move past a finger's jitter ended, so that a slow
		// scroll, a few pixels at a time, counts too.
		let last = pane.scrollTop;
		let shown = false;
		const onScroll = () => {
			const top = pane.scrollTop;
			shown = backToTopShown(shown, top, top - last, pane.clientHeight);
			if (Math.abs(top - last) > SCROLL_SLOP) last = top;
			// Scrolled away by a key while focused: the focus goes where
			// pressing it would have put it, not to the page.
			if (!shown && anchor.current?.contains(document.activeElement))
				focusTitle(pane);
			setShown(shown);
		};
		pane.addEventListener("scroll", onScroll, { passive: true });
		return () => pane.removeEventListener("scroll", onScroll);
	}, []);
	return (
		<div ref={anchor} className={styles.anchor}>
			{isShown && (
				<span className={styles.button}>
					<IconButton
						label={t("list.toTop")}
						icon={<ChevronUpIcon />}
						onPress={() => {
							const pane = anchor.current?.parentElement;
							// Before it hides, so the focus isn't left on nothing.
							if (pane) focusTitle(pane);
							scrollToTop(pane);
						}}
					/>
				</span>
			)}
		</div>
	);
}

/** Moves the focus to the pane's title, its first heading. */
function focusTitle(pane: HTMLElement) {
	pane.querySelector<HTMLElement>("h1, h2")?.focus({ preventScroll: true });
}
