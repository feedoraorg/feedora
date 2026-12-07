import { keepPreviousData, useInfiniteQuery } from "@tanstack/react-query";
import { type ReactNode, useEffect, useRef, useState } from "react";
import type { ListRoute } from "../../app/router";
import { api } from "../../lib/api";
import { t } from "../../lib/i18n";
import { IconButton } from "../../ui/IconButton";
import { NewestFirstIcon, TrendingUpIcon } from "../../ui/icons/icons";
import { CheckMenuItem, Menu, MenuTrigger } from "../../ui/Menu";
import { Select } from "../../ui/Select";
import { Switch } from "../../ui/Switch";
import { Rows } from "../list/ItemList";
import listStyles from "../list/ItemList.module.css";
import { sourceName } from "../sources/sources";
import { useSources } from "../sources/useSources";
import { useStatus } from "../status/useStatus";
import styles from "./Search.module.css";
import { SearchActions } from "./SearchActions";
import {
	DATE_RANGES,
	isSearchable,
	NO_FILTERS,
	type SearchFilters,
	searchKey,
	searchQuery,
} from "./search";

// Built on use, not at load: the interface language's catalog loads after
// this module (lib/language.ts).
const orders = () =>
	[
		{
			id: "relevance",
			label: t("search.order.relevance"),
			icon: <TrendingUpIcon />,
		},
		{
			id: "latest",
			label: t("search.order.latest"),
			icon: <NewestFirstIcon />,
		},
	] as const;

const dates = () =>
	DATE_RANGES.map((id) => ({ id, label: t(`search.date.${id}`) }));

const ALL_SOURCES = "all";

export type SearchPaneProps = {
	route: Extract<ListRoute, { view: "search" }>;
	/** The pane's header, with the order at its end. */
	header: (controls: ReactNode) => ReactNode;
	/** Back to the top, from the shell, which keeps its controls out of
	    this chunk's share of the libraries (vite.config.ts). */
	backToTop: ReactNode;
	className?: string;
};

/** The search view: the Order menu (Most relevant, Newest), ⋯, the filters and the results with
    their snippets. The filters stay while the words change. */
export function SearchPane({
	route,
	header,
	backToTop,
	className,
}: SearchPaneProps) {
	const { q } = route;
	const timeZone = useStatus().data?.time_zone ?? "UTC";
	const sources = useSources().data;
	const pane = useRef<HTMLElement>(null);
	const [chosen, setFilters] = useState(NO_FILTERS);
	// A source deleted meanwhile is no longer a choice.
	const filters: SearchFilters =
		chosen.source === null ||
		!sources ||
		sources.some((s) => s.id === chosen.source)
			? chosen
			: { ...chosen, source: null };
	const canSearch = isSearchable(q);
	const key = JSON.stringify(searchKey(q, filters));
	// The date range ends when the search started, so that its pages agree.
	const [started, setStarted] = useState(() => ({ key, at: Date.now() }));
	if (started.key !== key) setStarted({ key, at: Date.now() });
	const results = useInfiniteQuery({
		queryKey: searchKey(q, filters),
		queryFn: ({ pageParam, signal }) =>
			api("get", "/api/search", {
				signal,
				query: { ...searchQuery(q, filters, started.at), cursor: pageParam },
			}),
		initialPageParam: null as string | null,
		getNextPageParam: (page) => page.next_cursor,
		enabled: canSearch,
		// While typing, the results of the words so far stay until the next.
		placeholderData: keepPreviousData,
		// As the lists: rows never move under the user.
		staleTime: Infinity,
		gcTime: 0,
		refetchOnWindowFocus: false,
		refetchOnReconnect: false,
	});

	// Other results start at the top.
	const shownKey = useRef(key);
	useEffect(() => {
		if (key === shownKey.current) return;
		shownKey.current = key;
		pane.current?.scrollTo({ top: 0 });
	}, [key]);

	const order = orders().find(({ id }) => id === filters.order) ?? orders()[0];
	const change = (filter: Partial<SearchFilters>) =>
		setFilters({ ...filters, ...filter });

	return (
		<section ref={pane} className={className} aria-label={t("pane.list")}>
			{header(
				<>
					<MenuTrigger>
						<IconButton
							label={t("list.order", { order: order.label })}
							icon={order.icon}
						/>
						<Menu
							items={orders()}
							selectionMode="single"
							disallowEmptySelection
							selectedKeys={[order.id]}
							onAction={(id) => change({ order: id as SearchFilters["order"] })}
						>
							{(item) => (
								<CheckMenuItem id={item.id} textValue={item.label}>
									{item.label}
								</CheckMenuItem>
							)}
						</Menu>
					</MenuTrigger>
					<SearchActions
						q={q}
						source={sources?.find((s) => s.id === filters.source) ?? null}
						query={searchQuery(q, filters, started.at)}
						found={
							results.data?.pages.reduce(
								(n, page) => n + page.items.length,
								0,
							) ?? 0
						}
						more={results.hasNextPage}
					/>
				</>,
			)}
			<div className={styles.filters}>
				<Select
					aria-label={t("search.source")}
					options={[
						{ id: ALL_SOURCES, label: t("search.allSources") },
						...(sources ?? []).map((source) => ({
							id: String(source.id),
							label: sourceName(source),
						})),
					]}
					value={filters.source === null ? ALL_SOURCES : String(filters.source)}
					onChange={(id) =>
						change({ source: id === ALL_SOURCES ? null : Number(id) })
					}
				/>
				<Select
					aria-label={t("search.date")}
					options={dates()}
					value={filters.date}
					onChange={(date) => change({ date })}
				/>
				<Switch
					isSelected={filters.starred}
					onChange={(starred) => change({ starred })}
				>
					{t("search.starred")}
				</Switch>
			</div>
			{canSearch ? (
				<Rows
					route={route}
					query={results}
					empty={
						<p role="status" className={listStyles.empty}>
							{t("search.none")}
						</p>
					}
					timeZone={timeZone}
					scrollRoot={pane}
				/>
			) : (
				<p role="status" className={listStyles.empty}>
					{t("search.hint")}
				</p>
			)}
			{backToTop}
		</section>
	);
}
