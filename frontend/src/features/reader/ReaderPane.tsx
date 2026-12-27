// SPDX-License-Identifier: AGPL-3.0-only

import {
	Fragment,
	useCallback,
	useDeferredValue,
	useEffect,
	useRef,
} from "react";
import type { FocusMode } from "../../app/focusMode";
import { type ReaderPhase, useKept } from "../../app/readerPhase";
import { type ListRoute, routeUrl } from "../../app/router";
import { t } from "../../lib/i18n";
import { whenIdle } from "../../lib/idle";
import { ShortcutsOff } from "../../lib/shortcuts";
import { BackToTop } from "../../ui/BackToTop";
import { Article } from "./Article";
import { loadChat, loadHighlights } from "./lazyParts";
import styles from "./Reader.module.css";
import { loadMarkdown } from "./reader";

export type ReaderPaneProps = {
	/** The view the article opened from: Previous, Next and Back follow it. */
	route: ListRoute;
	timeZone: string;
	/** Focus, where it applies: the toolbar's button toggles it. */
	focus: FocusMode | null;
	/** Closing, it keeps showing the article it had, out of reach. */
	phase: ReaderPhase;
	className?: string;
	/** The frame around what it shows (Shell.module.css). */
	frameClassName?: string;
};

/** The reader pane: the open article, or a hint to pick one. */
export function ReaderPane({
	route,
	timeZone,
	focus,
	phase,
	className,
	frameClassName,
}: ReaderPaneProps) {
	const shown = useKept(route.itemId === null ? null : route, phase, routeUrl);
	const itemId = shown?.itemId ?? null;
	const isClosing = phase === "closing";
	// The list's selection paints first; the article renders after it, as a
	// transition, so that a long article doesn't delay the click's feedback.
	const shownId = useDeferredValue(itemId);

	// Loaded while the browser is idle, so that the first article opens at once.
	useEffect(
		() =>
			whenIdle(() => {
				void loadMarkdown().catch(() => {});
				void loadChat().catch(() => {});
				void loadHighlights().catch(() => {});
			}),
		[],
	);
	const pane = useRef<HTMLElement>(null);
	// Always mounted, so that screen readers announce what appears in it.
	const status = useRef<HTMLParagraphElement>(null);
	const announce = useCallback((text: string) => {
		if (status.current) status.current.textContent = text;
	}, []);

	return (
		<section
			ref={pane}
			className={`${className ?? ""} ${styles.pane}`}
			aria-label={t("pane.reader")}
			data-pane="reader"
		>
			<p ref={status} role="status" className={styles.announce} />
			<ShortcutsOff value={isClosing}>
				<div className={frameClassName} inert={isClosing}>
					<Fragment key={shownId ?? "none"}>
						{/* With nothing open, the pane doesn't show (Shell.module.css). */}
						{shownId === null ? null : (
							<Article
								route={{ ...(shown ?? route), itemId: shownId }}
								id={shownId}
								timeZone={timeZone}
								pane={pane}
								announce={announce}
								focus={focus}
							/>
						)}
					</Fragment>
				</div>
			</ShortcutsOff>
			<BackToTop />
		</section>
	);
}
