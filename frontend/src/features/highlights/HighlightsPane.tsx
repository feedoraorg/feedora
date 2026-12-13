import { useInfiniteQuery } from "@tanstack/react-query";
import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { useLocale } from "react-aria-components";
import {
	type ListRoute,
	navigate,
	parseRoute,
	routeUrl,
} from "../../app/router";
import { api, retryServerErrors } from "../../lib/api";
import { t } from "../../lib/i18n";
import { timeAgo } from "../../lib/time";
import { Button } from "../../ui/Button";
import { Link } from "../../ui/Link";
import type { SearchFieldProps } from "../../ui/SearchField";
import { useListShortcuts } from "../list/ItemList";
import { showList } from "../list/shownList";
import { isNetworkError } from "../status/status";
import { useStatus } from "../status/useStatus";
import styles from "./Highlights.module.css";
import { HIGHLIGHTS_KEY } from "./highlights";
import { goToHighlight } from "./listing";

// The search waits for a pause in typing, as the sidebar's.
const TYPING_PAUSE = 250;

export type HighlightsPaneProps = {
	route: Extract<ListRoute, { view: "highlights" }>;
	header: (controls: ReactNode) => ReactNode;
	/** Back to the top and the search box, from the shell, which keeps their
	    controls out of this chunk's share of the libraries (vite.config.ts). */
	backToTop: ReactNode;
	searchField: (props: SearchFieldProps) => ReactNode;
	className?: string;
};

/** The Highlights view (product §5, Highlights): every highlight, newest
    first, with Search highlights above. A row opens its article scrolled to
    the highlight; Previous and Next follow the rows' articles. */
export function HighlightsPane({
	route,
	header,
	backToTop,
	searchField,
	className,
}: HighlightsPaneProps) {
	const { locale } = useLocale();
	const timeZone = useStatus().data?.time_zone ?? "UTC";
	const pane = useRef<HTMLElement>(null);
	const end = useRef<HTMLDivElement>(null);
	const list = useRef<HTMLOListElement>(null);
	// The highlight whose row was opened last.
	const [opened, setOpened] = useState<number | null>(null);
	// The box follows the URL (Back, the sidebar's row) unless typing.
	const [words, setWords] = useState(route.q);
	const [shownQ, setShownQ] = useState(route.q);
	const typing = useRef<ReturnType<typeof setTimeout>>(undefined);
	if (shownQ !== route.q) {
		setShownQ(route.q);
		if (typing.current === undefined) setWords(route.q);
	}
	useEffect(() => () => clearTimeout(typing.current), []);
	const query = useInfiniteQuery({
		queryKey: [...HIGHLIGHTS_KEY, route.q.trim()],
		queryFn: ({ signal, pageParam }) =>
			api("get", "/api/highlights", {
				signal,
				query: {
					...(route.q.trim() ? { q: route.q.trim() } : {}),
					...(pageParam ? { cursor: pageParam } : {}),
				},
			}),
		initialPageParam: null as string | null,
		getNextPageParam: (page) => page.next_cursor,
		retry: retryServerErrors,
		// As the lists: rows never move under the user; changes invalidate.
		staleTime: Infinity,
	});
	const { data, hasNextPage, isFetching, fetchNextPage } = query;
	const rows = useMemo(
		() => data?.pages.flatMap((page) => page.highlights) ?? null,
		[data],
	);
	const canLoadMore = hasNextPage && !query.isFetchNextPageError && !isFetching;

	// Previous and Next, j and k step through the rows' articles, each once.
	const articles = useMemo(() => {
		const seen = new Set<number>();
		const unique = [];
		for (const row of rows ?? []) {
			if (seen.has(row.item_id)) continue;
			seen.add(row.item_id);
			unique.push({ id: row.item_id, title: row.title });
		}
		return unique;
	}, [rows]);
	const ids = useMemo(() => articles.map(({ id }) => id), [articles]);
	useListShortcuts(route, ids, list);
	useEffect(() => {
		if (!rows) return showList(null);
		showList({
			articles,
			loadMore: canLoadMore ? () => void fetchNextPage() : null,
		});
	}, [rows, articles, canLoadMore, fetchNextPage]);
	useEffect(() => () => showList(null), []);

	useEffect(() => {
		const target = end.current;
		if (!target || !canLoadMore) return;
		const observer = new IntersectionObserver(
			([entry]) => {
				if (entry?.isIntersecting) void fetchNextPage();
			},
			{ root: pane.current, rootMargin: "0px 0px 200% 0px" },
		);
		observer.observe(target);
		return () => observer.disconnect();
	}, [canLoadMore, fetchNextPage]);

	// The words of a search typed a moment ago, in the view as it is then:
	// none once it was left.
	const search = (value: string) => {
		clearTimeout(typing.current);
		typing.current = undefined;
		const now = parseRoute(location.href);
		if (now.view !== "highlights" || now.q === value) return;
		navigate({ ...now, q: value, itemId: null }, { replace: true });
	};
	const now = Date.now();
	let content: ReactNode = null;
	if (!rows) {
		if (query.isError && !isNetworkError(query.error))
			content = (
				<p role="alert" className={styles.empty}>
					{query.error.message}
				</p>
			);
	} else if (rows.length === 0) {
		content = (
			<p role="status" className={styles.empty}>
				{t(route.q.trim() ? "highlights.noMatch" : "highlights.none")}
			</p>
		);
	} else {
		// The open article's row: the one opened, else its first.
		const open = rows.filter((row) => row.item_id === route.itemId);
		const current = (open.find((row) => row.id === opened) ?? open[0])?.id;
		content = (
			<ol ref={list} className={styles.rows}>
				{rows.map((row) => (
					<li key={row.id} data-id={row.item_id}>
						<Link
							href={routeUrl({ ...route, itemId: row.item_id })}
							isCurrent={row.id === current}
							className={styles.rowLink}
							onPress={() => {
								clearTimeout(typing.current);
								typing.current = undefined;
								setOpened(row.id);
								goToHighlight(row.item_id, row.id);
							}}
						>
							<span className={styles.rowQuote} dir="auto">
								{row.quote}
							</span>
							{row.note && (
								<span className={styles.rowNote} dir="auto">
									{row.note}
								</span>
							)}
							<span className={styles.rowMeta}>
								<span className={styles.rowTitle} dir="auto">
									{row.title}
								</span>
								{row.source && <span dir="auto">{row.source}</span>}
								<time dateTime={row.created_at}>
									{timeAgo(row.created_at, now, timeZone, locale)}
								</time>
							</span>
						</Link>
					</li>
				))}
			</ol>
		);
	}
	return (
		<section ref={pane} className={className} aria-label={t("pane.list")}>
			{header(null)}
			<div className={styles.search}>
				{searchField({
					label: t("highlights.search"),
					placeholder: t("highlights.search"),
					value: words,
					onChange: (value) => {
						setWords(value);
						clearTimeout(typing.current);
						typing.current = setTimeout(() => search(value), TYPING_PAUSE);
					},
					onSubmit: search,
				})}
			</div>
			{content}
			<div ref={end}>
				{query.isFetchNextPageError && !isFetching && (
					<Button onPress={() => void fetchNextPage()}>
						{t("list.retry")}
					</Button>
				)}
			</div>
			{backToTop}
		</section>
	);
}
