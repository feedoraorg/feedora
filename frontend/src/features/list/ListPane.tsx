import { type InfiniteData, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useDeferredValue, useRef, useState } from "react";
import type { ListView } from "../../app/boot";
import type { ListRoute } from "../../app/router";
import type { ItemPage } from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";
import { useMediaQuery } from "../../lib/media";
import { Banner } from "../../ui/Banner";
import { IconButton } from "../../ui/IconButton";
import {
	NewestFirstIcon,
	OldestFirstIcon,
	TrendingUpIcon,
} from "../../ui/icons/icons";
import { CheckMenuItem, Menu, MenuTrigger } from "../../ui/Menu";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { SavedSearchButton } from "../search/SavedSearchButton";
import {
	type DetailsMode,
	SourceDetailsButton,
} from "../sources/SourceDetails";
import { SourceNotice } from "../sources/SourceNotice";
import { useSources } from "../sources/useSources";
import { useStatus } from "../status/useStatus";
import { EditTopicButton } from "../topics/TopicButtons";
import { useOldestFirst, useTop, useUnreadOnly } from "./filter";
import { ItemList } from "./ItemList";
import styles from "./ItemList.module.css";
import { itemsKey, newCount } from "./items";
import { MarkAllRead } from "./MarkAllRead";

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

/** The list pane: header with Unread | All and the Order menu (Top, Latest
    newest or oldest first; not in Starred), the "N new" banner and the
    articles. */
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
	const [top, setTop] = useTop(view);
	const [oldest, setOldest] = useOldestFirst(view);
	const choice = { unread, top, oldest };
	const order = orders().find(
		({ id }) => id === (top ? "top" : oldest ? "oldest" : "newest"),
	) as ReturnType<typeof orders>[number];
	// The other choice's list renders as a transition (architecture §14).
	const shownUnread = useDeferredValue(unread);
	const shownTop = useDeferredValue(top);
	const shownOldest = useDeferredValue(oldest);
	const shown = { unread: shownUnread, top: shownTop, oldest: shownOldest };
	const pane = useRef<HTMLElement>(null);
	const count = newCount(view, status);
	const [details, setDetails] = useState<DetailsMode | null>(null);
	const source = useSources().data?.find(
		(source) => view.view === "source" && source.id === view.id,
	);
	// On a phone the reader takes the list's place (Shell.module.css).
	const isHidden = useMediaQuery("(width < 768px)") && route.itemId !== null;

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

	// Starred has no choices, and nothing to mark read.
	const controls = view.view !== "starred" && (
		<>
			<SegmentedControl
				label={t("list.filter")}
				options={filters()}
				value={unread ? "unread" : "all"}
				onChange={(value) => {
					pane.current?.scrollTo({ top: 0 });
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
						pane.current?.scrollTo({ top: 0 });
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
			<MarkAllRead
				view={view}
				choice={choice}
				name={name ?? ""}
				hasShortcut={!isHidden}
			/>
			{view.view === "source" && (
				<SourceDetailsButton
					id={view.id}
					mode={details}
					onModeChange={setDetails}
				/>
			)}
			{view.view === "saved" && <SavedSearchButton id={view.id} />}
			{view.view === "topic" && <EditTopicButton id={view.id} />}
		</>
	);

	return (
		<section ref={pane} className={className} aria-label={t("pane.list")}>
			{header(controls)}
			{source && <SourceNotice source={source} onOpen={setDetails} />}
			{/* Over the rows, so that it never moves what the user is reading. */}
			<div
				role="status"
				aria-label={t("list.newRegion")}
				className={styles.newRegion}
			>
				{count > 0 && (
					<Banner action={{ label: t("list.refresh"), onPress: refresh }}>
						{plural("list.new", count)}
					</Banner>
				)}
			</div>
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
		</section>
	);
}
