// SPDX-License-Identifier: AGPL-3.0-only

import { useId, useLayoutEffect, useRef } from "react";
import { useLocale } from "react-aria-components";
import type { HiddenItem } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { timeAgo } from "../../lib/time";
import { Button } from "../../ui/Button";
import { Link } from "../../ui/Link";
import { MORE_ROWS, ShowMore, useShownRows } from "../../ui/ShowMore";
import { useStatus } from "../status/useStatus";
import styles from "./Filters.module.css";
import { hiddenBy } from "./filters";
import { useHidden, useRestore, useRules } from "./useFilters";

/** Settings › Fetching & filters › Recently hidden: the articles the rules hid
    in the last 30 days, each with its rule and Restore; the first 10, then
    Show more, which loads the next page when the loaded rows run out. */
export function RecentlyHidden() {
	const hidden = useHidden();
	const rules = useRules().data;
	const timeZone = useStatus().data?.time_zone ?? "UTC";
	const { locale } = useLocale();
	const { shown, more, listRef } = useShownRows();
	// What follows the rows: Show more, or the empty list's text.
	const endRef = useRef<HTMLElement>(null);
	// Where the focus goes once a restored row is gone: another row's
	// Restore, or null for what follows the rows.
	const focusNext = useRef<Element | null | undefined>(undefined);
	useLayoutEffect(() => {
		const next = focusNext.current;
		if (next === undefined) return;
		focusNext.current = undefined;
		const end = endRef.current;
		const target = (next ?? end)?.querySelector("button") ?? end;
		target?.focus();
	});

	if (!hidden.data) {
		return (
			hidden.isError && (
				<div className={styles.empty}>
					<p>{hidden.error.message}</p>
					<Button onPress={() => void hidden.refetch()}>
						{t("list.retry")}
					</Button>
				</div>
			)
		);
	}
	const items = hidden.data.pages.flatMap((page) => page.items);
	const now = Date.now();
	const total = Math.max(hidden.data.pages.at(-1)?.total ?? 0, items.length);
	const rows = items.slice(0, shown);
	const end = (rows.length < items.length || hidden.hasNextPage) && (
		<ShowMore
			ref={(element) => {
				endRef.current = element;
			}}
			shown={rows.length}
			total={total}
			onPress={() => {
				more(rows.length);
				// The next 50 rows go past the loaded ones.
				if (rows.length + MORE_ROWS > items.length && hidden.hasNextPage) {
					void hidden.fetchNextPage();
				}
			}}
			isPending={hidden.isFetchingNextPage}
		/>
	);
	if (items.length === 0) {
		// Every loaded article may have been restored while more remain.
		return (
			end || (
				<p
					ref={(element) => {
						endRef.current = element;
					}}
					className={styles.empty}
					tabIndex={-1}
				>
					{t("hidden.none")}
				</p>
			)
		);
	}
	return (
		<>
			<ul ref={listRef} className={styles.hidden}>
				{rows.map((item) => (
					<HiddenRow
						key={item.id}
						item={item}
						rule={hiddenBy(item.rule_id, rules)}
						hiddenAgo={timeAgo(item.hidden_at, now, timeZone, locale)}
						onLeave={(next) => {
							focusNext.current = next;
						}}
					/>
				))}
			</ul>
			{end}
		</>
	);
}

/** One hidden article. Once restored its row goes, with its button: if the
    focus was in the row, it moves to the next row's Restore, else the previous
    one's, else to Show more or the empty list's text. */
function HiddenRow({
	item,
	rule,
	hiddenAgo,
	onLeave,
}: {
	item: HiddenItem;
	rule: string | null;
	hiddenAgo: string;
	/** Called as the row goes while it holds the focus, with the row that
	    takes it, or null when it was the only one. */
	onLeave: (next: Element | null) => void;
}) {
	const titleId = useId();
	const rowRef = useRef<HTMLLIElement>(null);
	const restore = useRestore(() => {
		const row = rowRef.current;
		if (row?.contains(document.activeElement)) {
			onLeave(row.nextElementSibling ?? row.previousElementSibling);
		}
	});
	return (
		<li ref={rowRef} className={styles.item}>
			<div className={styles.itemText}>
				<Link href={item.url} isExternal className={styles.itemTitle}>
					<span id={titleId} dir="auto">
						{item.title}
					</span>
				</Link>
				<span className={styles.meta}>
					{item.sources.map((source) => (
						<span key={source.id} dir="auto">
							{source.title}
						</span>
					))}
					{rule && <span>{rule}</span>}
					<time dateTime={item.hidden_at}>{hiddenAgo}</time>
				</span>
			</div>
			<Button
				aria-describedby={titleId}
				onPress={() => restore.mutate(item.id)}
				isPending={restore.isPending}
			>
				{t("hidden.restore")}
			</Button>
		</li>
	);
}
