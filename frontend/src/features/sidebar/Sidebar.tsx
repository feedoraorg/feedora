// SPDX-License-Identifier: AGPL-3.0-only

import { type ReactNode, useEffect, useRef, useState } from "react";
import {
	type LinkOptions,
	openView,
	type Route,
	routeUrl,
	useRoute,
} from "../../app/router";
import type { Source, SourceCount } from "../../lib/apiTypes";
import { IS_DEMO } from "../../lib/demo";
import { t } from "../../lib/i18n";
import { areShortcutsOn } from "../../lib/shortcuts";
import { IconButton } from "../../ui/IconButton";
import {
	ActivityIcon,
	AlertIcon,
	BanIcon,
	BasketIcon,
	EyeOffIcon,
	FlameIcon,
	HighlighterIcon,
	InboxIcon,
	KeyboardIcon,
	NewspaperIcon,
	PauseIcon,
	RefreshIcon,
	SearchIcon,
	SettingsIcon,
	SlidersIcon,
	StarIcon,
	SunIcon,
	TagIcon,
} from "../../ui/icons/icons";
import { NavButton, NavLink } from "../../ui/NavLink";
import { NavSection } from "../../ui/NavSection";
import { SearchField } from "../../ui/SearchField";
import { useCategories } from "../categories/categories";
import { useStoredChoice } from "../list/filter";
import { OfflineMark } from "../offline/OfflineMark";
import { useSavedSearches } from "../search/savedSearches";
import { MAX_QUERY, openSearch } from "../search/search";
import { AddSourceButton } from "../sources/AddSourceButton";
import { SourceIcon } from "../sources/SourceIcon";
import {
	isListed,
	type SourceState,
	sourceName,
	sourceState,
} from "../sources/sources";
import { useRefreshAll, useSources } from "../sources/useSources";
import { useStatus } from "../status/useStatus";
import { deviceTimeZone, systemNeedsAttention } from "../system/notices";
import { NewTopicButton, SuggestTopicsButton } from "../topics/TopicButtons";
import { useTopics } from "../topics/topics";
import { CategoryRows } from "./CategoryRows";
import styles from "./Sidebar.module.css";

const STATE_ICONS: Record<SourceState, () => ReactNode> = {
	turnedOff: BanIcon,
	failing: AlertIcon,
	signedOut: AlertIcon,
	changed: AlertIcon,
	paused: PauseIcon,
	gone: BanIcon,
};

export type SidebarProps = {
	/** Runs when a view or page is opened. */
	onNavigate?: () => void;
	/** Opens the keyboard shortcuts. */
	onShortcuts: () => void;
	/** Whether typing in the search box searches, rather than Enter only: not
	    in the drawer, which a new page closes. */
	isSearchAsYouType?: boolean;
	/** Puts focus in the search box when the sidebar appears. */
	autoFocusSearch?: boolean;
};

/** Whether the section `name` is folded, remembered on this device. */
function useFolded(name: string) {
	const key = `feedora.sidebar.${name}`;
	return useStoredChoice(key, "folded");
}

const total = (counts: SourceCount[] = []) =>
	counts.reduce((sum, { count }) => sum + count, 0);

// The pause in typing after which the results follow the words.
const TYPING_PAUSE = 250;

// Its views open in place of the one shown (product.md, Back).
const AS_VIEW: LinkOptions = { as: "view" };

/** Search, the views with their counts, the sources and the app's pages. */
export function Sidebar({
	onNavigate,
	onShortcuts,
	isSearchAsYouType = false,
	autoFocusSearch = false,
}: SidebarProps) {
	const route = useRoute();
	const refreshAll = useRefreshAll();
	const status = useStatus().data;
	const sources = useSources().data ?? [];
	const listed = sources.filter(isListed);
	const savedSearches = useSavedSearches().data ?? [];
	const topics = useTopics().data ?? [];
	const categories = useCategories().data ?? [];
	const categoryCounts = new Map(
		status?.unread.categories.map((c) => [c.id, c.count]),
	);
	const counts = new Map(status?.unread.sources.map((s) => [s.id, s.count]));
	const now = Date.now();
	// The box shows the search view's query, and keeps what is typed until
	// the query changes.
	const q = route.view === "search" ? route.q : "";
	const [query, setQuery] = useState(q);
	const [shownQ, setShownQ] = useState(q);
	if (q !== shownQ) {
		setShownQ(q);
		// What is typed stays as it is, leading spaces included.
		if (q !== query.trimStart()) setQuery(q);
	}
	const typing = useRef<ReturnType<typeof setTimeout>>(undefined);
	useEffect(() => () => clearTimeout(typing.current), []);
	// A space after the last word ends it, so only leading ones go.
	const search = (value: string) => openSearch(value.trimStart());

	const folds = {
		topic: useFolded("topics"),
		saved: useFolded("saved"),
		source: useFolded("sources"),
	};
	// A folded section opens while the current view is one of its rows, so
	// that the row shows, when the sidebar appears or the view changes, until
	// its heading is pressed.
	const section =
		route.view === "topic" ||
		route.view === "saved" ||
		route.view === "source" ||
		route.view === "category"
			? route.view === "category"
				? "source"
				: route.view
			: null;
	const current = section && "id" in route ? `${route.view}/${route.id}` : null;
	const [shown, setShown] = useState<string | null>(null);
	const [opened, setOpened] = useState(section);
	if (current !== shown) {
		setShown(current);
		setOpened(section);
	}
	const fold = (view: keyof typeof folds) => ({
		isFolded: folds[view][0] && opened !== view,
		onFoldedChange: (isFolded: boolean) => {
			setOpened(null);
			folds[view][1](isFolded);
		},
	});

	// For views without an id, current with or without an open article.
	const link = (to: Route, icon: ReactNode, name: ReactNode, count = 0) => (
		<li>
			<NavLink
				href={routeUrl(to)}
				icon={icon}
				count={count}
				// A trend's list is Trending's.
				isCurrent={
					route.view === to.view ||
					(to.view === "trending" && route.view === "trend")
				}
				onPress={onNavigate}
				routerOptions={AS_VIEW}
			>
				{name}
			</NavLink>
		</li>
	);

	// A section of named views, alphabetical as the API sends them, shown once
	// one exists or with a way to `add` one (buttons beside the heading).
	const named = (
		view: "topic" | "saved",
		heading: string,
		views: { id: number; name: string }[],
		icon: ReactNode,
		counts: SourceCount[] = [],
		add?: ReactNode,
	) =>
		(views.length > 0 || add) && (
			<NavSection
				title={heading}
				{...fold(view)}
				count={total(counts)}
				actions={add}
			>
				<ul className={styles.list}>
					{views.map(({ id, name }) => (
						<li key={id}>
							<NavLink
								href={routeUrl({ view, id, itemId: null })}
								icon={icon}
								count={counts.find((c) => c.id === id)?.count}
								isCurrent={route.view === view && route.id === id}
								onPress={onNavigate}
								routerOptions={AS_VIEW}
							>
								<span dir="auto" title={name}>
									{name}
								</span>
							</NavLink>
						</li>
					))}
				</ul>
			</NavSection>
		);

	// A source's row; `isChild` under its category.
	const sourceRow = (source: Source, isChild = false) => {
		const state = sourceState(source, now);
		const StateIcon = state && STATE_ICONS[state];
		return (
			<li key={source.id} className={isChild ? styles.child : undefined}>
				<NavLink
					href={routeUrl({
						view: "source",
						id: source.id,
						itemId: null,
					})}
					icon={<SourceIcon kind={source.kind} src={source.icon_url} />}
					count={counts.get(source.id)}
					isCurrent={route.view === "source" && route.id === source.id}
					onPress={onNavigate}
					routerOptions={AS_VIEW}
				>
					<span dir="auto" title={sourceName(source)}>
						{sourceName(source)}
					</span>
					{StateIcon && (
						<span
							role="img"
							aria-label={t(`source.${state}`)}
							className={styles.state}
						>
							<StateIcon />
						</span>
					)}
					{!source.in_stream && (
						<span
							role="img"
							aria-label={t("source.notInStream")}
							className={styles.state}
						>
							<EyeOffIcon />
						</span>
					)}
				</NavLink>
			</li>
		);
	};

	return (
		<nav aria-label={t("pane.sidebar")} className={styles.sidebar}>
			<div className={styles.views}>
				<div className={styles.appName}>
					{/* The app's icon, as on the sign-in page: the favicon the browser
					    already has, so no script carries it. */}
					<img src="/favicon.svg" alt="" width={24} height={24} />
					{t("app.name")}
					<OfflineMark />
				</div>
				<SearchField
					autoFocus={autoFocusSearch}
					label={t("search.label")}
					placeholder={t("search.placeholder")}
					value={query}
					maxLength={MAX_QUERY}
					onChange={(value) => {
						setQuery(value);
						clearTimeout(typing.current);
						// From another view, once there are words to search.
						if (
							isSearchAsYouType &&
							(route.view === "search" || value.trim())
						) {
							// Not once another page or article has opened meanwhile.
							const at = location.href;
							typing.current = setTimeout(() => {
								if (location.href === at) search(value);
							}, TYPING_PAUSE);
						}
					}}
					onSubmit={(value) => {
						clearTimeout(typing.current);
						if (!value.trim() && route.view !== "search") return;
						search(value);
						onNavigate?.();
					}}
				/>
				<ul className={styles.list}>
					{link(
						{ view: "stream", itemId: null },
						<InboxIcon />,
						<span>{t("view.stream")}</span>,
						status?.unread.stream,
					)}
					{link(
						{ view: "today", itemId: null },
						<SunIcon />,
						<span>{t("view.today")}</span>,
						status?.unread.today,
					)}
					{link(
						{ view: "trending" },
						<FlameIcon />,
						<span>{t("view.trending")}</span>,
						status?.trending,
					)}
					{link(
						{ view: "starred", itemId: null },
						<StarIcon />,
						<span>{t("view.starred")}</span>,
						status?.starred,
					)}
					{/* Once one exists, or while open (product §5, Highlights). */}
					{(!!status?.highlights || route.view === "highlights") &&
						link(
							{ view: "highlights", q: "", itemId: null },
							<HighlighterIcon />,
							<span>{t("view.highlights")}</span>,
							status?.highlights,
						)}
					{link(
						{ view: "digests", id: null },
						<NewspaperIcon />,
						<span>{t("view.digests")}</span>,
						status?.unread_digests,
					)}
					{/* Under Digests, while it holds articles or is open (product §8). */}
					{(!!status?.picked || route.view === "picked") && (
						<li className={styles.child}>
							<NavLink
								href={routeUrl({ view: "picked", itemId: null })}
								icon={<BasketIcon />}
								count={status?.picked}
								isCurrent={route.view === "picked"}
								onPress={onNavigate}
								routerOptions={AS_VIEW}
							>
								<span>{t("view.picked")}</span>
							</NavLink>
						</li>
					)}
				</ul>
				{named(
					"saved",
					t("sidebar.savedSearches"),
					savedSearches,
					<SearchIcon />,
					status?.unread.saved,
				)}
				{named(
					"topic",
					t("sidebar.topics"),
					topics,
					<TagIcon />,
					status?.unread.topics,
					// The + first, as in the Sources heading.
					<>
						<NewTopicButton />
						{status?.topic_suggestions != null && (
							<SuggestTopicsButton count={status.topic_suggestions} />
						)}
					</>,
				)}
				<NavSection
					title={t("sidebar.sources")}
					{...fold("source")}
					count={listed.reduce((sum, { id }) => sum + (counts.get(id) ?? 0), 0)}
					actions={
						<>
							<AddSourceButton
								onAdded={(source) => {
									openView(
										{ view: "source", id: source.id, itemId: null },
										{ added: true },
									);
									onNavigate?.();
								}}
								// The drawer closes, so that Open on the notice shows the page.
								onSaved={() => onNavigate?.()}
							/>
							<IconButton
								label={t("sources.refreshAll")}
								icon={<RefreshIcon />}
								shortcut="refreshAll"
								isDisabled={IS_DEMO}
								onPress={refreshAll}
							/>
							<IconButton
								label={t("sources.manage")}
								icon={<SlidersIcon />}
								onPress={() => {
									openView({ view: "sources", id: null });
									onNavigate?.();
								}}
							/>
						</>
					}
				>
					<ul className={styles.list}>
						{/* Saved pages first, then the categories, then the sources
						    without one (product §5). */}
						{listed
							.filter((source) => source.kind === "pages")
							.map((source) => sourceRow(source))}
						{categories.map((category) => (
							<CategoryRows
								key={category.id}
								category={category}
								count={categoryCounts.get(category.id)}
								route={route}
								onNavigate={onNavigate}
								sourceIds={listed
									.filter((source) => source.category_id === category.id)
									.map(({ id }) => id)}
							>
								{listed
									.filter((source) => source.category_id === category.id)
									.map((source) => sourceRow(source, true))}
							</CategoryRows>
						))}
						{listed
							.filter(
								(source) =>
									source.kind !== "pages" &&
									!categories.some(({ id }) => id === source.category_id),
							)
							.map((source) => sourceRow(source))}
					</ul>
				</NavSection>
			</div>
			<ul className={`${styles.list} ${styles.footer}`}>
				{link(
					{ view: "settings", section: "" },
					<SettingsIcon />,
					<span>{t("view.settings")}</span>,
				)}
				{link(
					{ view: "system" },
					<ActivityIcon />,
					<>
						<span>{t("view.system")}</span>
						{status && systemNeedsAttention(status, deviceTimeZone(), now) && (
							<span
								role="img"
								aria-label={t("system.needsAttention")}
								className={styles.dot}
							/>
						)}
					</>,
				)}
				{/* Shortcuts need a keyboard, which touch screens rarely have. Turned
				    off, this is the only way back to their switch. */}
				<li className={areShortcutsOn() ? styles.keyboardOnly : undefined}>
					<NavButton icon={<KeyboardIcon />} onPress={onShortcuts}>
						<span>{t("shortcuts.title")}</span>
					</NavButton>
				</li>
			</ul>
		</nav>
	);
}
