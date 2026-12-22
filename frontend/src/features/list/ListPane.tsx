import { type InfiniteData, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useDeferredValue, useRef, useState } from "react";
import { isMarkView, type ListView } from "../../app/boot";
import { type ListRoute, navigate, openView } from "../../app/router";
import type { ItemPage } from "../../lib/apiTypes";
import { IS_DEMO } from "../../lib/demo";
import { plural, t } from "../../lib/i18n";
import { useMediaQuery } from "../../lib/media";
import { BackToTop } from "../../ui/BackToTop";
import { Banner } from "../../ui/Banner";
import { Button } from "../../ui/Button";
import { IconButton } from "../../ui/IconButton";
import { DisabledInDemo } from "../../ui/InDemo";
import {
	EllipsisIcon,
	NewestFirstIcon,
	OldestFirstIcon,
	TrendingUpIcon,
} from "../../ui/icons/icons";
import {
	afterFocusOn,
	CheckMenuItem,
	Menu,
	MenuItem,
	MenuTrigger,
} from "../../ui/Menu";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { CategoryDialog } from "../categories/CategoryDialog";
import { useCategories } from "../categories/categories";
import { askNewDigest } from "../digests/digests";
import { FeedAddressDialog } from "../published/FeedAddressDialog";
import { SavedSearchDialog } from "../search/SavedSearchButton";
import { useSavedSearches } from "../search/savedSearches";
import { openSourceDetails } from "../sources/openDetails";
import { SourceNotice } from "../sources/SourceNotice";
import { useSources } from "../sources/useSources";
import { useStatus } from "../status/useStatus";
import { EditTopicDialog } from "../topics/TopicButtons";
import { useTopics } from "../topics/topics";
import { useTrend } from "../trends/trends";
import { useListChoice, useOldestFirst, useTop, useUnreadOnly } from "./filter";
import { ItemList } from "./ItemList";
import styles from "./ItemList.module.css";
import { itemsKey, newCount } from "./items";
import { useMarkAllRead } from "./MarkAllRead";
import { useClearPicks } from "./picks";

// Built on use, not at load: the interface language's catalog loads after
// this module (lib/language.ts).
const filters = () =>
	[
		{ id: "unread", label: t("list.filter.unread") },
		{ id: "all", label: t("list.filter.all") },
	] as const;
const orders = () =>
	[
		{ id: "top", label: t("list.order.top"), icon: <TrendingUpIcon /> },
		{ id: "newest", label: t("list.order.newest"), icon: <NewestFirstIcon /> },
		{ id: "oldest", label: t("list.order.oldest"), icon: <OldestFirstIcon /> },
	] as const;

export type ListPaneProps = {
	route: ListRoute;
	view: ListView;
	/** The view's name, once known. */
	name: string | null;
	/** The pane's header, with the list's controls at its end. */
	header: (controls: ReactNode) => ReactNode;
	className?: string;
};

// The ⋯ menu's items the demo can't do: a source's details still open.
const IN_DEMO = ["own", "feed", "pickArticles", "clearPicks"];

/** The list pane: header with Unread | All, the Order menu (Most relevant,
    Newest, Oldest) and the ⋯ menu, the same at every width (Starred has only
    the ⋯ menu, with Feed address…; Picked only the ⋯ menu, with Clear
    picks), the "N new" banner and the articles. */
export function ListPane({
	route,
	view,
	name,
	header,
	className,
}: ListPaneProps) {
	const queryClient = useQueryClient();
	const status = useStatus().data;
	const [unread, setUnread] = useUnreadOnly(view);
	const choice = useListChoice(view);
	const { top, oldest } = choice;
	// The other choice's list renders as a transition (architecture §14).
	const shownUnread = useDeferredValue(unread);
	const shownTop = useDeferredValue(top);
	const shownOldest = useDeferredValue(oldest);
	const shown = { unread: shownUnread, top: shownTop, oldest: shownOldest };
	const pane = useRef<HTMLElement>(null);
	const count = newCount(view, status);
	// An empty list loads new articles by itself (ItemList): no banner. Read
	// on each status change, which is when the count changes.
	const shownPages = queryClient.getQueryData<InfiniteData<ItemPage>>(
		itemsKey(view, shown),
	)?.pages;
	const isEmpty =
		shownPages?.every((page) => page.items.length === 0) === true &&
		!shownPages.at(-1)?.next_cursor;
	const source = useSources().data?.find(
		(source) => view.view === "source" && source.id === view.id,
	);
	// On a phone the reader takes the list's place (Shell.module.css).
	const isHidden = useMediaQuery("(width < 768px)") && route.itemId !== null;
	const markAll = useMarkAllRead({
		view,
		choice,
		name: name ?? "",
		hasShortcut: !isHidden,
	});
	// The view's own dialog: Source details, or Edit for a saved search, a
	// topic or a category.
	const [isEditing, setEditing] = useState(false);
	const more = useRef<HTMLButtonElement>(null);
	const topics = useTopics().data;
	const savedSearches = useSavedSearches().data;
	const categories = useCategories().data;
	// Its list stays 7 days once it left Trending (product §5).
	const isEnded = useTrend(view.view === "trend" ? view.id : 0, {
		enabled: view.view === "trend",
	}).data?.ended;
	// Feed address…, for the lists that can be published (product §13).
	const [isFeedOpen, setFeedOpen] = useState(false);
	const feedList =
		view.view === "starred"
			? { view: view.view }
			: view.view === "topic" ||
					view.view === "saved" ||
					view.view === "category" ||
					// A source read from a page has no feed of its own.
					(view.view === "source" && source?.kind === "web")
				? { view: view.view, id: view.id }
				: null;
	const clearPicks = useClearPicks();
	const own =
		view.view === "source"
			? {
					label: t("sourceDetails.open"),
					found: !!source,
					open: () => openSourceDetails(view.id),
				}
			: view.view === "saved"
				? {
						label: t("savedSearch.open"),
						found: !!savedSearches?.some(({ id }) => id === view.id),
						open: () => setEditing(true),
					}
				: view.view === "topic"
					? {
							label: t("topic.edit"),
							found: !!topics?.some(({ id }) => id === view.id),
							open: () => setEditing(true),
						}
					: view.view === "category"
						? {
								label: t("category.edit"),
								found: !!categories?.some(({ id }) => id === view.id),
								open: () => setEditing(true),
							}
						: null;

	const toTop = () => pane.current?.scrollTo({ top: 0 });
	const refresh = () => {
		pane.current?.scrollTo({ top: 0 });
		const key = itemsKey(view, choice);
		// Only the first page is fetched again; the rest load on scrolling.
		queryClient.setQueryData<InfiniteData<ItemPage>>(
			key,
			(data) =>
				data && {
					pages: data.pages.slice(0, 1),
					pageParams: data.pageParams.slice(0, 1),
				},
		);
		void queryClient.refetchQueries({ queryKey: key });
	};

	const moreMenu = (
		<MenuTrigger>
			<IconButton ref={more} label={t("list.more")} icon={<EllipsisIcon />} />
			<Menu
				disabledKeys={
					IS_DEMO
						? IN_DEMO.filter((key) => key !== "own" || view.view !== "source")
						: own?.found === false
							? ["own"]
							: []
				}
				onAction={(key) =>
					afterFocusOn(more.current, () =>
						key === "own"
							? own?.open()
							: key === "feed"
								? setFeedOpen(true)
								: key === "pickArticles"
									? navigate({ view: "pick" })
									: key === "clearPicks"
										? clearPicks()
										: markAll.ask(),
					)
				}
			>
				{!isMarkView(view) && (
					<MenuItem id="markAll">{t("list.markAll")}</MenuItem>
				)}
				{view.view === "picked" && (
					<MenuItem id="pickArticles">{t("digests.pickArticles")}</MenuItem>
				)}
				{view.view === "picked" && (
					<MenuItem id="clearPicks">{t("list.clearPicks")}</MenuItem>
				)}
				{own && <MenuItem id="own">{own.label}</MenuItem>}
				{feedList && <MenuItem id="feed">{t("listFeed.open")}</MenuItem>}
			</Menu>
		</MenuTrigger>
	);
	const feedDialog = feedList && (
		<FeedAddressDialog
			list={feedList}
			isOpen={isFeedOpen}
			onOpenChange={setFeedOpen}
		/>
	);

	// Starred and Picked have no choices, and nothing to mark read.
	const controls = isMarkView(view) ? (
		<>
			{/* While it holds articles: the digest is of them. */}
			{view.view === "picked" && !!status?.picked && (
				<Button
					variant="primary"
					isDisabled={IS_DEMO}
					onPress={() => {
						askNewDigest();
						navigate({ view: "digests", id: null });
					}}
				>
					{t("list.writeDigest")}
				</Button>
			)}
			{moreMenu}
			{feedDialog}
		</>
	) : (
		<>
			<ListChoices view={view} onChange={toTop} />
			{moreMenu}
			{markAll.dialog}
			{feedDialog}
			{view.view === "saved" && (
				<SavedSearchDialog
					id={view.id}
					isOpen={isEditing}
					onOpenChange={setEditing}
				/>
			)}
			{view.view === "topic" && (
				<EditTopicDialog
					id={view.id}
					isOpen={isEditing}
					onOpenChange={setEditing}
				/>
			)}
			{view.view === "category" && (
				<CategoryDialog
					id={view.id}
					isOpen={isEditing}
					onOpenChange={setEditing}
				/>
			)}
		</>
	);

	return (
		<section ref={pane} className={className} aria-label={t("pane.list")}>
			{header(controls)}
			{source && (
				<DisabledInDemo>
					<SourceNotice
						source={source}
						onOpen={(mode) => openSourceDetails(source.id, mode)}
					/>
				</DisabledInDemo>
			)}
			{isEnded && <p className={styles.orderLine}>{t("trending.ended")}</p>}
			{/* Over the rows, so that it never moves what the user is reading. */}
			<div
				role="status"
				aria-label={t("list.newRegion")}
				className={styles.newRegion}
			>
				{count > 0 && !isEmpty && (
					<Banner action={{ label: t("list.refresh"), onPress: refresh }}>
						{plural("list.new", count)}
					</Banner>
				)}
			</div>
			{/* Newest is every list's default: another order says so, as the
			    Order button's icon alone doesn't tell them apart at a glance. */}
			{!isMarkView(view) && (shown.top || shown.oldest) && (
				<p className={styles.orderLine}>
					{t(shown.top ? "list.orderLine.top" : "list.orderLine.oldest")}
				</p>
			)}
			<ItemList
				// Each view and choice is its own list, starting at the top.
				key={`${itemsKey(view, shown).join()}`}
				route={route}
				view={view}
				choice={shown}
				timeZone={status?.time_zone ?? "UTC"}
				scrollRoot={pane}
				onShowAll={() => setUnread(false)}
			/>
			<BackToTop />
		</section>
	);
}

/** A list's Unread | All and its Order menu (Most relevant, Newest,
    Oldest), remembered for `view`; `onChange` runs on each change. */
export function ListChoices({
	view,
	onChange,
}: {
	view: ListView;
	onChange: () => void;
}) {
	const [unread, setUnread] = useUnreadOnly(view);
	const [top, setTop] = useTop(view);
	const [oldest, setOldest] = useOldestFirst(view);
	const order = orders().find(
		({ id }) => id === (top ? "top" : oldest ? "oldest" : "newest"),
	) as ReturnType<typeof orders>[number];
	return (
		<>
			<SegmentedControl
				label={t("list.filter")}
				options={filters()}
				value={unread ? "unread" : "all"}
				onChange={(value) => {
					onChange();
					setUnread(value === "unread");
				}}
			/>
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
					onAction={(id) => {
						onChange();
						setTop(id === "top");
						// Latest keeps its direction while Top is chosen.
						if (id !== "top") setOldest(id === "oldest");
					}}
				>
					{(item) => (
						<CheckMenuItem id={item.id} textValue={item.label}>
							{item.label}
						</CheckMenuItem>
					)}
				</Menu>
			</MenuTrigger>
		</>
	);
}
