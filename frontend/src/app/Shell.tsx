// SPDX-License-Identifier: AGPL-3.0-only

import {
	type ReactNode,
	type RefObject,
	Suspense,
	useDeferredValue,
	useEffect,
	useRef,
	useState,
} from "react";
import { LoginPage } from "../features/auth/LoginPage";
import { SetupPage } from "../features/auth/SetupPage";
import { useCategories } from "../features/categories/categories";
import type { DigestsPageProps } from "../features/digests/DigestsPage";
import { answerNewDigest } from "../features/digests/digests";
import { listViewOf } from "../features/list/items";
import { ListPane } from "../features/list/ListPane";
import { OfflineBadge } from "../features/offline/OfflineMark";
import { useOfflineReading } from "../features/offline/useOfflineReading";
import { SavePage } from "../features/pages/SavePage";
import type { PlayerBarProps } from "../features/player/PlayerBar";
import { usePlaying } from "../features/player/player";
import { ReaderPane } from "../features/reader/ReaderPane";
import { useItem } from "../features/reader/useItem";
import type { SearchPaneProps } from "../features/search/SearchPane";
import { useSavedSearches } from "../features/search/savedSearches";
import {
	LoadFailed,
	loadSections,
	type PageHeader,
	SettingsPage,
} from "../features/settings/SettingsPage";
import { useAppearance } from "../features/settings/useSettings";
import { Sidebar } from "../features/sidebar/Sidebar";
import { useRefreshAll, useSources } from "../features/sources/useSources";
import { StatusBanners } from "../features/status/StatusBanners";
import { useStatus } from "../features/status/useStatus";
import { useTopics } from "../features/topics/topics";
import { useTrend } from "../features/trends/trends";
import { ApiError } from "../lib/api";
import { IS_DEMO } from "../lib/demo";
import { t } from "../lib/i18n";
import { whenIdle } from "../lib/idle";
import { scrollToTop } from "../lib/scroll";
import { useShortcut } from "../lib/shortcuts";
import { whenOpened } from "../lib/whenOpened";
import { BackToTop } from "../ui/BackToTop";
import { Bar } from "../ui/Bar";
import { LinkButton, PlainButton } from "../ui/Button";
import { Drawer } from "../ui/Drawer";
import { IconButton } from "../ui/IconButton";
import { ArrowLeftIcon, PanelLeftIcon } from "../ui/icons/icons";
import { SearchField } from "../ui/SearchField";
import { SkipLink } from "../ui/SkipLink";
import { filterKey } from "./boot";
import { useFocusMode } from "./focusMode";
import { type ReaderPhase, useReaderPhase } from "./readerPhase";
import {
	type ListRoute,
	openView,
	type Route,
	routeUrl,
	useBackWhileOpen,
	useRoute,
} from "./router";
import styles from "./Shell.module.css";
import { ShortcutsDialog } from "./ShortcutsDialog";
import { documentTitle, unreadCount, viewName } from "./title";
import { useSidebar } from "./useSidebar";

function PageLoadFailed({ header }: { header: PageHeader }) {
	return (
		<>
			{header()}
			<LoadFailed />
		</>
	);
}

function DigestsLoadFailed({ header, listClassName }: DigestsPageProps) {
	return (
		<section className={listClassName} aria-label={t("view.digests")}>
			{header()}
			<LoadFailed />
		</section>
	);
}

function PaneLoadFailed({
	header,
	className,
}: Pick<SearchPaneProps, "header" | "className">) {
	return (
		<section className={className} aria-label={t("pane.list")}>
			{header(null)}
			<LoadFailed />
		</section>
	);
}

const SystemPage = whenOpened(
	() => import("../features/system/SystemPage").then((m) => m.SystemPage),
	PageLoadFailed,
);
// With noVNC's client.
const SignInPage = whenOpened(
	() => import("../features/browser/SignInPage").then((m) => m.SignInPage),
	PageLoadFailed,
);
const DigestsPage = whenOpened(
	() => import("../features/digests/DigestsPage").then((m) => m.DigestsPage),
	DigestsLoadFailed,
);
// Loaded once something plays (architecture §12), with the digests: only
// they play for now, and a chunk of its own changed how the build splits the
// initial code, adding 5 kB to it.
const PlayerBar = whenOpened<PlayerBarProps>(
	() => import("../features/digests/DigestsPage").then((m) => m.PlayerBar),
	() => null,
);
const SearchPane = whenOpened(
	() => import("../features/search/SearchPane").then((m) => m.SearchPane),
	PaneLoadFailed,
);
// The first launch only.
const FirstSources = whenOpened(
	() => import("../features/sources/FirstSources").then((m) => m.FirstSources),
	LoadFailed,
);
const SourcesPage = whenOpened(
	() => import("../features/sources/SourcesPage").then((m) => m.SourcesPage),
	PaneLoadFailed,
);
const TrendingPage = whenOpened(
	() => import("../features/trends/TrendingPage").then((m) => m.TrendingPage),
	PaneLoadFailed,
);
const HighlightsPane = whenOpened(
	() =>
		import("../features/highlights/HighlightsPane").then(
			(m) => m.HighlightsPane,
		),
	PaneLoadFailed,
);
const SimilarPane = whenOpened(
	() => import("../features/similar/SimilarPane").then((m) => m.SimilarPane),
	PaneLoadFailed,
);

export function Shell() {
	const route = useRoute();
	if (route.view === "login" || route.view === "setup") {
		return <SinglePage route={route} />;
	}
	return <Panes route={route} />;
}

/** Sign-in and setup: no sidebar, and no requests that need a session. */
function SinglePage({ route }: { route: Route }) {
	useDocumentTitle(documentTitle(viewName(route), 0));
	return route.view === "login" ? (
		<LoginPage next={route.next} />
	) : (
		<SetupPage />
	);
}

const ARTICLE_TITLE = "[data-pane=reader] h2";

/** Moves the focus to the first of the `selectors` that shows: the page's
    title, or the article's where the article shows alone, as on a phone. */
function focusFirst(...selectors: string[]) {
	for (const selector of selectors) {
		const element = document.querySelector<HTMLElement>(selector);
		if (element?.checkVisibility()) return element.focus();
	}
}

/** The list a route shows, whichever article is open. */
function listUrl(route: ListRoute): string {
	return routeUrl({ ...route, itemId: null });
}

function Panes({ route }: { route: Route }) {
	// Another list renders as a transition (architecture §14): until it is
	// ready the panes keep the list they had, with its header and reader, while
	// the sidebar marks the new one. An article opened in the same list shows
	// at once.
	const shown = useDeferredValue(route);
	const paneRoute =
		"itemId" in route && "itemId" in shown && listUrl(shown) !== listUrl(route)
			? shown
			: route;
	const sourcesQuery = useSources();
	const sources = sourcesQuery.data;
	// A digest being written shows in the reader pane, on a phone too.
	const [isWriting, setWriting] = useState(false);
	const savedQuery = useSavedSearches();
	const savedSearches = savedQuery.data;
	const topicsQuery = useTopics();
	const topics = topicsQuery.data;
	const categoriesQuery = useCategories();
	const categories = categoriesQuery.data;
	const statusQuery = useStatus();
	const status = statusQuery.data;
	const isSimilar = paneRoute.view === "similar";
	// Its title only, as the reader loaded it, mostly.
	const similarTo = useItem(isSimilar ? paneRoute.id : 0, {
		enabled: isSimilar,
		staleTime: Infinity,
	}).data?.title;
	const isTrend = paneRoute.view === "trend";
	const trendQuery = useTrend(isTrend ? paneRoute.id : 0, {
		enabled: isTrend,
	});
	const trendName = trendQuery.data?.name;
	// The first launch, decided once the sources first load: with none, the
	// stream is "Add your first sources" until the user starts reading or
	// opens another view once there is a source.
	const [isFirstLaunch, setFirstLaunch] = useState<boolean>();
	if (isFirstLaunch === undefined && sources) {
		setFirstLaunch(sources.length === 0);
	} else if (isFirstLaunch && sources?.length && route.view !== "stream") {
		// Moving on with a source, such as to one added from the sidebar.
		setFirstLaunch(false);
	}
	const welcome =
		isFirstLaunch === true &&
		paneRoute.view === "stream" &&
		paneRoute.itemId === null;
	const knownName = welcome
		? t("firstSources.title")
		: viewName(
				paneRoute,
				sources,
				savedSearches,
				topics,
				similarTo,
				categories,
				trendName,
			);
	// Without a name once what names it has loaded, the view is gone. One just
	// added is still being loaded.
	const named = {
		source: sourcesQuery,
		saved: savedQuery,
		topic: topicsQuery,
		category: categoriesQuery,
		trend: trendQuery,
	};
	const naming =
		knownName === null && paneRoute.view in named
			? named[paneRoute.view as keyof typeof named]
			: null;
	const isGone =
		naming !== null &&
		!naming.isFetching &&
		(naming.isSuccess ||
			(naming.error instanceof ApiError && naming.error.status === 404));
	const name = isGone ? t("view.notFound") : knownName;
	const sidebar = useSidebar(routeUrl(route));
	// Back closes the drawer, as phone apps do (product.md, Back).
	useBackWhileOpen(sidebar.isDrawerOpen, () => sidebar.setDrawerOpen(false));
	// An open article, or an open digest or one being written (product §5).
	const isReaderOpen =
		("itemId" in paneRoute && paneRoute.itemId !== null) ||
		(route.view === "digests" && (route.id !== null || isWriting)) ||
		(route.view === "sources" && route.id !== null);
	const focus = useFocusMode(isReaderOpen);
	const isFocused = focus?.isFocused ?? false;
	// The grid whose columns slide as the reader opens and closes.
	const panes = useRef<HTMLDivElement>(null);
	const phase = useReaderPhase(isReaderOpen, panes);
	const [isHelpOpen, setHelpOpen] = useState(false);
	const playing = usePlaying();
	useShortcut("help", () => setHelpOpen(true));
	const refreshAll = useRefreshAll();
	useShortcut("refreshAll", IS_DEMO ? null : refreshAll);
	useAppearance();
	useOfflineReading();
	useEffect(() => whenIdle(() => void loadSections().catch(() => {})), []);
	// Write digest in Picked is answered once another view shows instead of
	// Digests, so that it can't open New digest on a later visit.
	useEffect(() => {
		if (route.view !== "digests") answerNewDigest();
	}, [route.view]);
	// A digest the server writes, started before a reload or on another
	// device: followed here too (product §8). Asked again on each status
	// while it writes, so a follow that failed, a phone woken offline,
	// joins again; one that runs here already ignores it.
	const writingView = status?.writing_digest?.view;
	const writingId = status?.writing_digest?.id ?? null;
	const writingJob = status?.writing_digest?.job ?? "";
	const statusAt = statusQuery.dataUpdatedAt;
	useEffect(() => {
		if (!writingView || !statusAt) return;
		void import("../features/digests/DigestsPage").then(
			(module) =>
				module.joinWriting({ view: writingView, id: writingId }, writingJob),
			() => {
				// Not loaded: the Digests page shows why when it opens.
			},
		);
	}, [writingView, writingId, writingJob, statusAt]);

	// A list's title scrolls it back to the top (product §5).
	const isList =
		!welcome &&
		("itemId" in paneRoute ||
			paneRoute.view === "digests" ||
			paneRoute.view === "trending");
	const title = (text: string) => (
		<h1 className={styles.title} dir="auto" tabIndex={-1}>
			{isList ? (
				// As the reader's bar title, for a pointer: Home does it from the keys.
				<PlainButton
					className={styles.titleButton}
					excludeFromTabOrder
					onPress={(event) =>
						scrollToTop(event.target.closest(`.${styles.list}`))
					}
				>
					{text}
				</PlainButton>
			) : (
				text
			)}
		</h1>
	);
	// A trend's list goes back to Trending, at every width (product §5).
	const parent = paneRoute.view === "trend" && (
		<IconButton
			label={t("trending.back")}
			icon={<ArrowLeftIcon />}
			onPress={() => openView({ view: "trending" })}
		/>
	);
	// `back`, on a phone, replaces the sidebar button; so does `parent`,
	// which comes after it on a wider screen.
	const header = (controls?: ReactNode, back?: ReactNode) => (
		<Bar
			ref={sidebar.headerRef}
			className={styles.header}
			data-back={back || parent ? "" : undefined}
		>
			{back && <span className={styles.back}>{back}</span>}
			<span className={styles.sidebarButton}>
				<IconButton
					label={t(sidebar.isShown ? "sidebar.hide" : "sidebar.show")}
					icon={
						sidebar.isShown ? (
							<PanelLeftIcon />
						) : (
							<OfflineBadge>
								<PanelLeftIcon />
							</OfflineBadge>
						)
					}
					shortcut="sidebar"
					onPress={sidebar.toggle}
				/>
			</span>
			{parent}
			{/* A source's name is known once the sources load. */}
			{parent && name && (
				<span className={styles.titleStack}>
					<span className={styles.parentName}>{t("view.trending")}</span>
					{title(name)}
				</span>
			)}
			{!parent && name && title(name)}
			{controls && <div className={styles.controls}>{controls}</div>}
		</Bar>
	);

	// The list pane before its content.
	const emptyList = (label: string) => (
		<section className={styles.list} aria-label={label}>
			{header()}
		</section>
	);

	let content: ReactNode;
	if (welcome) {
		content = (
			<main className={styles.page}>
				{header()}
				<Suspense>
					<FirstSources onDone={() => setFirstLaunch(false)} />
				</Suspense>
			</main>
		);
	} else if (isGone && !isReaderOpen) {
		content = (
			<NotFound header={header()}>
				<p role="alert">{t("error.not_found")}</p>
			</NotFound>
		);
	} else if ("itemId" in paneRoute) {
		const view = listViewOf(paneRoute);
		content = paneArea(
			{ panes, phase, isFocused },
			<>
				{view ? (
					<ListPane
						// Another view starts at the top of a new pane.
						key={filterKey(view)}
						route={paneRoute}
						view={view}
						name={name}
						header={header}
						className={styles.list}
					/>
				) : paneRoute.view === "search" ||
					paneRoute.view === "similar" ||
					paneRoute.view === "highlights" ? (
					<Suspense fallback={emptyList(t("pane.list"))}>
						{paneRoute.view === "search" ? (
							<SearchPane
								route={paneRoute}
								header={header}
								backToTop={<BackToTop />}
								className={styles.list}
							/>
						) : paneRoute.view === "highlights" ? (
							<HighlightsPane
								route={paneRoute}
								header={header}
								backToTop={<BackToTop />}
								searchField={(props) => <SearchField {...props} />}
								className={styles.list}
							/>
						) : (
							<SimilarPane
								route={paneRoute}
								header={header}
								backToTop={<BackToTop />}
								className={styles.list}
							/>
						)}
					</Suspense>
				) : (
					emptyList(t("pane.list"))
				)}
				<ReaderPane
					route={paneRoute}
					timeZone={status?.time_zone ?? "UTC"}
					focus={focus}
					phase={phase}
					className={styles.reader}
					frameClassName={styles.frame}
				/>
			</>,
		);
	} else if (route.view === "settings") {
		content = (
			<main className={styles.page}>
				<SettingsPage section={route.section} header={header} />
			</main>
		);
	} else if (route.view === "save") {
		content = (
			<main className={styles.page}>
				{header()}
				<SavePage url={route.url} />
			</main>
		);
	} else if (route.view === "digests" || route.view === "pick") {
		// As the Stream: the digests, and the open one beside them; Pick
		// articles… as a page, the same element keeping New digest's state.
		const id = route.view === "digests" ? route.id : null;
		content = paneArea(
			{ panes, phase, isFocused, isPage: route.view === "pick" },
			<Suspense fallback={emptyList(t("view.digests"))}>
				<DigestsPage
					id={id}
					isPicking={route.view === "pick"}
					header={header}
					backToTop={<BackToTop />}
					listClassName={styles.list}
					readerClassName={styles.reader}
					frameClassName={styles.frame}
					phase={phase}
					onWriting={setWriting}
					focus={focus}
				/>
			</Suspense>,
		);
	} else if (route.view === "signIn") {
		content = (
			<main className={styles.page}>
				<Suspense fallback={header()}>
					{/* Another address is another sign-in. */}
					<SignInPage key={route.url} url={route.url} header={header} />
				</Suspense>
			</main>
		);
	} else if (route.view === "sources") {
		// A list like the others, its details as its reader (product §2,
		// Sources page).
		content = paneArea(
			{ panes, phase, isFocused },
			<Suspense fallback={emptyList(t("view.sources"))}>
				<SourcesPage
					header={header}
					backToTop={<BackToTop />}
					className={styles.list}
					openId={route.id}
					paneClassName={styles.reader}
					frameClassName={styles.frame}
					phase={phase}
				/>
			</Suspense>,
		);
	} else if (route.view === "trending") {
		// A list like the others (product §5, Layout), with no reader: its
		// trends open their own lists.
		content = paneArea(
			{ phase: "closed" },
			<Suspense fallback={emptyList(t("view.trending"))}>
				<TrendingPage
					header={header}
					backToTop={<BackToTop />}
					className={styles.list}
				/>
			</Suspense>,
		);
	} else if (route.view === "system") {
		content = (
			<main className={styles.page}>
				<Suspense fallback={header()}>
					<SystemPage header={header} />
				</Suspense>
			</main>
		);
	} else {
		content = <NotFound header={header()} />;
	}

	return (
		<div
			className={styles.shell}
			data-sidebar={sidebar.isCollapsed || isFocused ? "collapsed" : "shown"}
		>
			<PageTitle
				name={name}
				count={unreadCount(paneRoute, status)}
				itemId={"itemId" in route ? route.itemId : null}
			/>
			<SkipLink onPress={() => focusFirst("main h1", ARTICLE_TITLE)}>
				{t("skip.content")}
			</SkipLink>
			{"itemId" in paneRoute && paneRoute.itemId !== null && (
				<SkipLink onPress={() => focusFirst(ARTICLE_TITLE)}>
					{t("skip.article")}
				</SkipLink>
			)}
			{/* Rendered only when shown: on a phone the hidden sidebar's render
			    alone made a long task (Lighthouse TBT 70-220 ms, else 20 ms). */}
			{sidebar.isPane && !isFocused && (
				<div ref={sidebar.paneRef} className={styles.sidebar}>
					<Sidebar onShortcuts={() => setHelpOpen(true)} isSearchAsYouType />
				</div>
			)}
			<Drawer
				label={t("pane.sidebar")}
				isOpen={sidebar.isDrawerOpen}
				onOpenChange={sidebar.setDrawerOpen}
			>
				<Sidebar
					autoFocusSearch={sidebar.isDrawerSearch}
					onNavigate={() => sidebar.setDrawerOpen(false)}
					// Over the drawer, as Add source: closing both at once would
					// take the list's Back step for the drawer's and close it too.
					onShortcuts={() => setHelpOpen(true)}
				/>
			</Drawer>
			<ShortcutsDialog isOpen={isHelpOpen} onOpenChange={setHelpOpen} />
			{content}
			{playing && (
				<Suspense fallback={null}>
					<div className={styles.player}>
						<PlayerBar playing={playing} />
					</div>
				</Suspense>
			)}
			<StatusBanners />
		</div>
	);
}

/** A mistyped address, or a view that is gone: a way on. */
function NotFound({
	header,
	children,
}: {
	header: ReactNode;
	children?: ReactNode;
}) {
	return (
		<main className={styles.page}>
			{header}
			<div className={styles.notFound}>
				{children}
				<LinkButton href="/">{t("view.toStream")}</LinkButton>
			</div>
		</main>
	);
}

/** The content area of the panes (Shell.module.css): the container whose
    width decides whether the list and the reader show side by side, and the
    grid of the two. `isPage`: a page instead (Pick articles…), in the same
    elements, so that what it holds keeps its state. A plain function, not a
    component, so that its `main` is the one a page has in its place and
    stays the same element from view to view. */
function paneArea(
	{
		panes,
		phase,
		isFocused = false,
		isPage = false,
	}: {
		panes?: RefObject<HTMLDivElement | null>;
		phase: ReaderPhase;
		isFocused?: boolean;
		isPage?: boolean;
	},
	children: ReactNode,
) {
	return (
		<main className={isPage ? styles.page : styles.area}>
			<div
				ref={panes}
				className={isPage ? styles.contents : styles.panes}
				data-reader={phase}
				data-focus={isFocused || undefined}
			>
				{children}
			</div>
		</main>
	);
}

/** The browser tab's title: the open article's once the reader has loaded
    it, else the view's. A component of its own, so that a change of the
    article doesn't render the whole shell. */
function PageTitle({
	name,
	count,
	itemId,
}: {
	name: string | null;
	count: number;
	itemId: number | null;
}) {
	const article = useItem(itemId ?? 0, { enabled: false }).data?.title;
	useDocumentTitle(documentTitle(article ?? name, count));
	return null;
}

function useDocumentTitle(title: string) {
	useEffect(() => {
		document.title = title;
	}, [title]);
}
