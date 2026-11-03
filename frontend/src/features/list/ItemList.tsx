import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import { type RefObject, useEffect, useRef, useState } from "react";
import { type ListView, listQuery } from "../../app/boot";
import { type ListRoute, routeUrl } from "../../app/router";
import { api } from "../../lib/api";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { isNetworkError, setStatusSince } from "../status/status";
import styles from "./ItemList.module.css";
import { ItemRow } from "./ItemRow";
import { itemsKey } from "./items";

/** The articles of a list view, newest first, 50 more each time the end
    comes near. Nothing refetches by itself, so rows never move under the
    user: only Refresh or opening the view again reloads it. */
export function useItems(view: ListView, unread: boolean) {
	return useInfiniteQuery({
		queryKey: itemsKey(view, unread),
		// In development, StrictMode's second mount fetches the first page
		// again: the first mount took over app/boot.ts's request and was
		// cancelled.
		queryFn: ({ pageParam, signal }) =>
			api("get", "/api/items", {
				signal,
				query: { ...listQuery(view, unread), cursor: pageParam },
			}),
		initialPageParam: null as string | null,
		getNextPageParam: (page) => page.next_cursor,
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
	unread: boolean;
	timeZone: string;
	/** The pane that scrolls the list. */
	scrollRoot: RefObject<HTMLElement | null>;
	onShowAll: () => void;
};

export function ItemList({
	route,
	view,
	unread,
	timeZone,
	scrollRoot,
	onShowAll,
}: ItemListProps) {
	const queryClient = useQueryClient();
	const query = useItems(view, unread);
	const { data, hasNextPage, isFetching, fetchNextPage } = query;
	// A failed page waits for Try again. Nothing loads while Refresh reloads
	// the first page, which a next page would cancel.
	const canLoadMore = hasNextPage && !query.isFetchNextPageError && !isFetching;
	const now = useMinuteClock();
	const end = useRef<HTMLDivElement>(null);

	const newest = data?.pages[0]?.newest;
	useEffect(() => {
		if (newest !== undefined) setStatusSince(newest, queryClient);
	}, [newest, queryClient]);
	useEffect(() => () => setStatusSince(null, queryClient), [queryClient]);

	useEffect(() => {
		const target = end.current;
		if (!target || !canLoadMore) return;
		// About two screens ahead, so that scrolling rarely reaches the end.
		const observer = new IntersectionObserver(
			([entry]) => {
				if (entry?.isIntersecting) void fetchNextPage();
			},
			{ root: scrollRoot.current, rootMargin: "0px 0px 200% 0px" },
		);
		observer.observe(target);
		return () => observer.disconnect();
	}, [canLoadMore, fetchNextPage, scrollRoot]);

	if (!data) {
		// A lost connection shows its banner and reloads the list once back.
		return query.isError && !isNetworkError(query.error) ? (
			<p role="alert" className={styles.empty}>
				{query.error.message}
			</p>
		) : null;
	}
	const items = data.pages.flatMap((page) => page.items);
	if (items.length === 0) {
		if (!unread) {
			return (
				<p className={styles.empty}>
					{t(view.view === "starred" ? "list.noStarred" : "list.noArticles")}
				</p>
			);
		}
		return (
			<div className={styles.empty}>
				<p className={styles.caughtUp}>{t("list.caughtUp")}</p>
				<Button onPress={onShowAll}>{t("list.showAll")}</Button>
			</div>
		);
	}
	return (
		<>
			<ol className={styles.items}>
				{items.map((item) => (
					<ItemRow
						key={item.id}
						item={item}
						href={routeUrl({ ...route, itemId: item.id })}
						isCurrent={item.id === route.itemId}
						now={now}
						timeZone={timeZone}
					/>
				))}
			</ol>
			<div ref={end} className={styles.end}>
				{query.isFetchNextPageError && !isFetching && (
					<Button onPress={() => void fetchNextPage()}>
						{t("list.retry")}
					</Button>
				)}
			</div>
		</>
	);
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
