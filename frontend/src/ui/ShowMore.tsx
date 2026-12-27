// SPDX-License-Identifier: AGPL-3.0-only

import {
	type Ref,
	useCallback,
	useId,
	useLayoutEffect,
	useRef,
	useState,
} from "react";
import { useLocale } from "react-aria-components";
import { t } from "../lib/i18n";
import { Button } from "./Button";
import styles from "./ShowMore.module.css";

/** The rows a long list shows first. */
const FIRST_ROWS = 10;
/** The rows each Show more adds. */
export const MORE_ROWS = 50;

/** How many rows of a long list are shown: the first 10, then 50 more with
    each `more(shownNow)`, `shownNow` being the rows on screen. Once more are
    shown, the first new row of the list `listRef` names takes the focus, if
    Show more had it at the press and still has it, or went with it. */
export function useShownRows() {
	const [shown, setShown] = useState(FIRST_ROWS);
	const list = useRef<HTMLElement | null>(null);
	// A callback, so that any list element takes it.
	const listRef = useCallback((element: HTMLElement | null) => {
		list.current = element;
	}, []);
	// The row to focus once it is there, which may wait for a page to load,
	// and the element that had the focus at the press.
	const pending = useRef<{ row: number; from: Element } | null>(null);
	useLayoutEffect(() => {
		if (!pending.current) return;
		const { row: index, from } = pending.current;
		const row = list.current?.children[index];
		if (!(row instanceof HTMLElement)) return;
		pending.current = null;
		const active = document.activeElement;
		// Focus moved elsewhere meanwhile: it stays there.
		if (active !== from && !(active === document.body && !from.isConnected)) {
			return;
		}
		row.tabIndex = -1;
		row.focus();
	});
	const more = (shownNow: number) => {
		const active = document.activeElement;
		pending.current = active?.closest("[data-show-more]")
			? { row: shownNow, from: active }
			: null;
		setShown(shownNow + MORE_ROWS);
	};
	return { shown, more, listRef };
}

/** What ends a long list while rows remain: Show more, with how many rows
    are shown of how many. */
export function ShowMore({
	shown,
	total,
	onPress,
	isPending,
	ref,
}: {
	shown: number;
	total: number;
	onPress: () => void;
	/** The next rows are loading. */
	isPending?: boolean;
	ref?: Ref<HTMLDivElement>;
}) {
	const { locale } = useLocale();
	const countId = useId();
	return (
		<div ref={ref} className={styles.more} data-show-more>
			<Button
				onPress={onPress}
				isPending={isPending}
				aria-describedby={countId}
			>
				{t("showMore.label")}
			</Button>
			<span id={countId} className={styles.count}>
				{t("showMore.count", {
					shown: shown.toLocaleString(locale),
					total: total.toLocaleString(locale),
				})}
			</span>
		</div>
	);
}
