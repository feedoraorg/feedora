// SPDX-License-Identifier: AGPL-3.0-only

import {
	type InfiniteData,
	type UseInfiniteQueryResult,
	useInfiniteQuery,
	useQueryClient,
} from "@tanstack/react-query";
import {
	type ReactNode,
	type RefObject,
	useEffect,
	useMemo,
	useRef,
	useState,
} from "react";
import { useLocale } from "react-aria-components";
import { useBackFocus } from "../../app/backFocus";
import {
	isMarkView,
	type ListChoice,
	type ListView,
	listQuery,
} from "../../app/boot";
import { type ListRoute, navigate, routeUrl } from "../../app/router";
import { api } from "../../lib/api";
import type { ItemRow as Row, SearchRow } from "../../lib/apiTypes";
import { IS_DEMO } from "../../lib/demo";
import { t } from "../../lib/i18n";
import { useShortcut } from "../../lib/shortcuts";
import { timeAgo } from "../../lib/time";
import { Button } from "../../ui/Button";
import { Link } from "../../ui/Link";
import { useIsAway } from "../offline/reach";
import { openStep, type Step } from "../reader/step";
import { useSettings } from "../settings/useSettings";
import { useSourceStats } from "../sources/sourceStats";
import { useSourceName } from "../sources/useSources";
import { isNetworkError, setStatusList } from "../status/status";
import { useStatus } from "../status/useStatus";
import { useCompactRows } from "./density";
import { useFirstFetch } from "./firstFetch";
import styles from "./ItemList.module.css";
import { ItemRow } from "./ItemRow";
import {
	itemsKey,
	loadOverChanges,
	markedPages,
	newCount,
	pageWith,
	stepTo,
	withoutRepeats,
} from "./items";
import { showList } from "./shownList";
import { changesNow } from "./state";
import { useSwipeActions } from "./swipe";
import { useLoadAhead } from "./useLoadAhead";

/** The articles of a list view in its chosen order, 50 more each time the
    end comes near. Nothing refetches by itself, so rows never move under the
    user: only Refresh or opening the view again reloads it. */
export function useItems(view: ListView, choice: ListChoice) {
	const queryClient = useQueryClient();
	return useInfiniteQuery({
		queryKey: itemsKey(view, choice),
		// In development, StrictMode's second mount fetches the first page
		// again: the first mount took over app/boot.ts's request and was
		// cancelled.
		queryFn: ({ pageParam, signal }) =>
			loadOverChanges(
				() =>
					api("get", "/api/items", {
						signal,
						query: { ...listQuery(view, choice), cursor: pageParam },
					}),
				pageWith,
				changesNow(queryClient),
			),
		initialPageParam: null as string | null,
		getNextPageParam: (page) => page.next_cursor,
		select: withoutRepeats,
		staleTime: Infinity,
		// A view opened again starts fresh, at the top.
		gcTime: 0,
		refetchOnWindowFocus: false,
		refetchOnReconnect: false,
	});
}

export type ItemListProps = {
	route: ListRoute;
	view: ListView;
	choice: ListChoice;
	timeZone: string;
	/** The pane that scrolls the list. */
	scrollRoot: RefObject<HTMLElement | null>;
	onShowAll: () => void;
	onRefresh: () => void;
};

export function ItemList({
	route,
	view,
	choice,
	timeZone,
	scrollRoot,
	onShowAll,
	onRefresh,
}: ItemListProps) {
	const queryClient = useQueryClient();
	const query = useItems(view, choice);
	const newest = query.data?.pages[0]?.newest;
	useEffect(() => {
		if (newest !== undefined) setStatusList(newest, view, queryClient);
	}, [newest, view, queryClient]);
	useEffect(() => () => setStatusList(null, null, queryClient), [queryClient]);
	const isEmpty =
		query.data?.pages.every((page) => page.items.length === 0) === true &&
		!query.hasNextPage;
	const isWaiting = useFirstFetch(view, isEmpty);
	useReloadWhenEmpty(
		query,
		isEmpty,
		isWaiting,
		newCount(view, useStatus().data),
	);

	let empty: ReactNode;
	if (isWaiting) {
		empty = (
			<p role="status" className={styles.empty}>
				{t("list.firstFetch")}
			</p>
		);
	} else if (view.view === "picked") {
		empty = (
			<div className={styles.empty}>
				<p>{t("list.noPicked")}</p>
				<Button isDisabled={IS_DEMO} onPress={() => navigate({ view: "pick" })}>
					{t("digests.pickArticles")}
				</Button>
			</div>
		);
	} else if (!choice.unread && view.view === "source") {
		empty = (
			<div className={styles.empty}>
				<p>{t("list.noArticles")}</p>
				<HiddenByFilters sourceId={view.id} />
			</div>
		);
	} else if (!choice.unread) {
		empty = (
			<p className={styles.empty}>
				{t(view.view === "starred" ? "list.noStarred" : "list.noArticles")}
			</p>
		);
	} else {
		empty = (
			<div className={styles.empty}>
				<p className={styles.caughtUp}>{t("list.caughtUp")}</p>
				<Button onPress={onShowAll}>{t("list.showAll")}</Button>
			</div>
		);
	}
	return (
		<Rows
			route={route}
			query={query}
			empty={empty}
			timeZone={timeZone}
			scrollRoot={scrollRoot}
			mark={isMarkView(view) ? view.view : undefined}
			note={
				query.data?.pages.some((page) => page.reranked) && (
					<>
						<p>{t("list.reranked")}</p>
						<Button onPress={onRefresh}>{t("list.refresh")}</Button>
					</>
				)
			}
		/>
	);
}

/** What the filter rules hid of a source with nothing to show, with the way
    to it: the source would look broken otherwise. */
function HiddenByFilters({ sourceId }: { sourceId: number }) {
	const { locale } = useLocale();
	const hidden =
		useSourceStats().data?.find(({ id }) => id === sourceId)?.hidden ?? 0;
	if (hidden === 0) return null;
	return (
		<>
			<p>
				{t("list.hiddenByFilters", { count: hidden.toLocaleString(locale) })}
			</p>
			<Link href="/settings#hidden">{t("hidden.title")}</Link>
		</>
	);
}

/** An empty list has no rows to move under the user, so it loads its first
    page again, rather than offering Refresh, once the status poll counts new
    articles in its view (`newCount`), and once the source fetch it waited
    for is done. */
function useReloadWhenEmpty(
	query: { refetch: () => Promise<unknown> },
	isEmpty: boolean,
	isWaiting: boolean,
	newCount: number,
) {
	const { refetch } = query;
	const waited = useRef(isWaiting);
	useEffect(() => {
		const isFetched = waited.current && !isWaiting;
		waited.current = isWaiting;
		if (isEmpty && (isFetched || newCount > 0)) void refetch();
	}, [isEmpty, isWaiting, newCount, refetch]);
}

/** A page of rows: a list's, or a search's with snippets. */
export type RowPage = { items: (Row | SearchRow)[] };

export type RowsProps = {
	route: ListRoute;
	query: UseInfiniteQueryResult<InfiniteData<RowPage>>;
	/** Shown when there are no rows. */
	empty: ReactNode;
	timeZone: string;
	/** The pane that scrolls the rows. */
	scrollRoot: RefObject<HTMLElement | null>;
	/** Starred or Picked: unstarred or unpicked rows leave it (markedPages());
	    Starred's rows show no star. */
	mark?: "starred" | "picked";
	/** Shown after the last row. */
	note?: ReactNode;
};

/** The rows of a paged query, with the next page loading as the end comes
    near, and the list's shortcuts. */
export function Rows({
	route,
	query,
	empty,
	timeZone,
	scrollRoot,
	mark,
	note,
}: RowsProps) {
	const { hasNextPage, isFetching, fetchNextPage } = query;
	// A search that failed doesn't keep the earlier one's results.
	const data =
		query.isPlaceholderData && query.errorUpdateCount > 0
			? undefined
			: query.data;
	const open = route.itemId;
	// Starred shows no unstarred row, the open article's neither; Previous
	// and Next still step from its place until the reader moves on. Picked
	// alike.
	const pages = useMemo(
		() => (data && mark ? markedPages(data.pages, open, mark) : data?.pages),
		[data, mark, open],
	);
	const shown = useMemo(
		() => (pages && mark ? markedPages(pages, null, mark) : pages),
		[pages, mark],
	);
	// A failed page waits for Try again. Nothing loads while Refresh reloads
	// the first page, which a next page would cancel.
	const canLoadMore = hasNextPage && !query.isFetchNextPageError && !isFetching;
	const now = useMinuteClock();
	const { locale } = useLocale();
	const nameOf = useSourceName();
	const [isCompact] = useCompactRows();
	// Article pictures: in comfortable rows only. On until the settings load, as
	// by default, so that rows don't grow then.
	const showsPictures =
		useSettings().data?.article_pictures !== false && !isCompact;
	const onSwipe = useSwipeActions();
	const end = useRef<HTMLDivElement>(null);
	const rows = useRef<HTMLOListElement>(null);
	const ids = useMemo(
		() => pages?.flatMap((page) => page.items.map((item) => item.id)) ?? [],
		[pages],
	);
	useListShortcuts(route, ids, rows);
	const last = useBackToRow(route.itemId, rows);
	useOpenedInView(route.itemId, rows);
	useShowList(pages, canLoadMore ? fetchNextPage : null);

	useLoadAhead(end, canLoadMore, fetchNextPage, scrollRoot);

	// What follows is asked for again once Feedora is back.
	const isAway = useIsAway();
	const isCutShort =
		query.isFetchNextPageError && isNetworkError(query.error) && !isFetching;
	const wasAway = useRef(isAway);
	useEffect(() => {
		const isBack = wasAway.current && !isAway;
		wasAway.current = isAway;
		if (isBack && isCutShort) void fetchNextPage();
	}, [isAway, isCutShort, fetchNextPage]);

	if (!pages) {
		if (isAway && query.errorUpdateCount > 0)
			return (
				<p role="alert" className={styles.empty}>
					{t("offline.notKept")}
				</p>
			);
		// A lost connection shows its banner and reloads the list once back: it
		// is said here only if that failed too, and while it is tried again.
		const message =
			query.errorUpdateCount > 1 &&
			(!query.error || isNetworkError(query.error))
				? t("error.network_error")
				: query.isError && !isNetworkError(query.error) && query.error.message;
		return message ? (
			<p role="alert" className={styles.empty}>
				{message}
			</p>
		) : null;
	}
	const items = (shown ?? pages).flatMap((page) => page.items);
	// Starred may hide every loaded row: the end still loads the next page.
	if (items.length === 0 && !hasNextPage) return empty;
	const isEnd = isCutShort && isAway;
	return (
		<>
			{items.length === 0 && isEnd && empty}
			<ol
				ref={rows}
				className={styles.items}
				data-density={isCompact ? "compact" : undefined}
			>
				{items.map((item) => (
					<ItemRow
						key={item.id}
						item={item}
						href={routeUrl({ ...route, itemId: item.id })}
						isCurrent={item.id === route.itemId}
						isLast={item.id === last}
						source={item.sources[0] ? nameOf(item.sources[0]) : null}
						time={timeAgo(item.listed_at, now, timeZone, locale)}
						onSwipe={onSwipe}
						showsStar={mark !== "starred"}
						showsPicture={showsPictures}
					/>
				))}
			</ol>
			<div ref={end} className={styles.end}>
				{isEnd ? (
					<p>{t("offline.listEnd")}</p>
				) : query.isFetchNextPageError && !isFetching ? (
					<Button onPress={() => void fetchNextPage()}>
						{t("list.retry")}
					</Button>
				) : null}
				{!hasNextPage && note}
			</div>
		</>
	);
}

/** Back to the list (product §5): once the open article closes, the focus
    goes to the link of its row, without scrolling, unless it was moved
    somewhere still in sight meanwhile (a dialog, the sidebar). The reader
    and, on a phone or where the reader shows alone, the list hid it, so it fell to the
    page. Returns the article just closed, whose row keeps the selected look
    until another opens. */
function useBackToRow(
	open: number | null,
	rows: RefObject<HTMLOListElement | null>,
): number | null {
	const [last, setLast] = useState(open);
	if (open !== null && open !== last) setLast(open);
	useBackFocus(open, rows, (id) => `li[data-id="${id}"] a`);
	return open === null ? last : null;
}

/** Side by side: an article opened from the whole-width list narrows it to
    its column, which rewraps the rows; the opened row is kept in view once
    the columns have changed. Not where the list is hidden (the reader
    alone, a phone), whose place Back returns to. */
function useOpenedInView(
	open: number | null,
	rows: RefObject<HTMLOListElement | null>,
) {
	const opening = useRef(open);
	useEffect(() => {
		const before = opening.current;
		opening.current = open;
		if (open === null || before !== null) return;
		const row = rows.current?.querySelector(`li[data-id="${open}"]`);
		const panes = row?.closest<HTMLElement>("[data-reader]");
		if (!row || !panes) return;
		const keep = () => {
			if (row.checkVisibility({ visibilityProperty: true }))
				row.scrollIntoView({ block: "nearest" });
		};
		const onEnd = (event: TransitionEvent) => {
			if (event.target === panes) keep();
		};
		panes.addEventListener("transitionend", onEnd);
		// Without a transition (reduced motion), or one that never ends.
		const timer = setTimeout(keep, 400);
		return () => {
			clearTimeout(timer);
			panes.removeEventListener("transitionend", onEnd);
		};
	}, [open, rows]);
}

/** Shows the rows to the reader, for its Previous and Next. */
function useShowList(
	pages: readonly RowPage[] | undefined,
	fetchNextPage: (() => Promise<unknown>) | null,
) {
	useEffect(() => {
		// None until the first page came: the reader can't tell yet whether
		// the list holds the open article.
		if (!pages) return showList(null);
		const articles = pages.flatMap((page) =>
			page.items.map(({ id, title }) => ({ id, title })),
		);
		showList({
			articles,
			loadMore: fetchNextPage && (() => void fetchNextPage()),
		});
	}, [pages, fetchNextPage]);
	useEffect(() => () => showList(null), []);
}

/** `j` and `k` open the next and previous article, `o` the focused one,
    and `o` or Enter the first when none is open. */
export function useListShortcuts(
	route: ListRoute,
	ids: readonly number[],
	rows: RefObject<HTMLOListElement | null>,
) {
	const open = (id: number | null, step?: Step) => {
		if (id === null) return;
		// With an article open, the next takes its place: Back still closes it.
		if (route.itemId !== null && step)
			openStep(route, id, step, { focus: false });
		else navigate({ ...route, itemId: id }, { replace: route.itemId !== null });
		const link = rows.current?.querySelector<HTMLElement>(
			`li[data-id="${id}"] a`,
		);
		// Focus on a row follows, so that Enter opens what j and k reached.
		if (rows.current?.contains(document.activeElement)) {
			link?.focus({ preventScroll: true });
		}
		// Scrolling also loads the next page near the end.
		link?.scrollIntoView({ block: "nearest" });
	};
	// An open article the list doesn't hold steps by the reader's neighbors.
	const isListed = route.itemId === null || ids.includes(route.itemId);
	useShortcut("next", () =>
		isListed ? open(stepTo(ids, route.itemId, 1), "next") : false,
	);
	useShortcut("previous", () =>
		isListed ? open(stepTo(ids, route.itemId, -1), "previous") : false,
	);
	useShortcut("open", () => {
		const focused = document.activeElement?.closest("li[data-id]");
		if (focused && rows.current?.contains(focused)) {
			return open(Number(focused.getAttribute("data-id")));
		}
		if (route.itemId === null) return open(ids[0] ?? null);
		return false;
	});
}

/** The current time, updated every minute, for relative times. */
function useMinuteClock(): number {
	const [now, setNow] = useState(Date.now);
	useEffect(() => {
		const timer = setInterval(() => setNow(Date.now()), 60_000);
		return () => clearInterval(timer);
	}, []);
	return now;
}
