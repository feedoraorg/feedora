import { useQueryClient } from "@tanstack/react-query";
import { type RefObject, useEffect, useMemo, useRef, useState } from "react";
import type { Key } from "react-aria-components";
import type { ListView } from "../../app/boot";
import { goBack, type ListRoute } from "../../app/router";
import type { Item, StateChange } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { useShortcut } from "../../lib/shortcuts";
import { IconButton, IconLink, IconToggle } from "../../ui/IconButton";
import {
	ArrowLeftIcon,
	ChevronDownIcon,
	ChevronUpIcon,
	EllipsisIcon,
	ExternalLinkIcon,
	StarIcon,
	ThumbsDownIcon,
	ThumbsUpIcon,
} from "../../ui/icons/icons";
import { Menu, MenuItem, MenuTrigger } from "../../ui/Menu";
import { Toolbar } from "../../ui/Toolbar";
import { showToast } from "../../ui/toasts";
import { useListChoice } from "../list/filter";
import { useItems } from "../list/ItemList";
import { listViewOf } from "../list/items";
import { type KnownState, knownState, useChangeState } from "../list/state";
import type { PullTarget } from "./pull";
import styles from "./Reader.module.css";
import { barHidden, isWebUrl, neighbors } from "./reader";
import { openStep, type Step, stepFocus } from "./step";
import { textChanges, useTextChange } from "./textChange";

// Within this many articles of the loaded list's end, the next page loads.
const LOAD_AHEAD = 3;

type ToolbarProps = { item: Item };

/** The open article's actions on a wide screen: one bar at the top. */
export function ArticleToolbar({ item }: ToolbarProps) {
	return (
		<Toolbar label={t("reader.toolbar")} className={styles.toolbar}>
			<StateButtons item={item} />
			<EndButtons item={item} />
		</Toolbar>
	);
}

/** The phone's top bar: Back to the list, Open original and ⋯. */
export function PhoneTopBar({
	item,
	route,
}: ToolbarProps & { route: ListRoute }) {
	return (
		<Toolbar label={t("reader.topBar")} className={styles.toolbar}>
			<IconButton
				label={t("reader.back")}
				icon={<ArrowLeftIcon />}
				onPress={() => goBack({ ...route, itemId: null })}
			/>
			<EndButtons item={item} />
		</Toolbar>
	);
}

type BottomBarProps = ToolbarProps & {
	route: ListRoute;
	/** The pane that scrolls the article. */
	pane: RefObject<HTMLElement | null>;
};

/** The phone's bottom bar: Previous, the state toggles and Next. It hides
    while the article scrolls on, and comes back on scrolling up. Pulling
    past the article's end or top opens the next or previous article too. */
export function PhoneBottomBar(props: BottomBarProps) {
	const view = listViewOf(props.route);
	return view ? (
		<ListBottomBar {...props} view={view} />
	) : (
		<BottomBar {...props} previous={null} next={null} />
	);
}

function ListBottomBar({
	view,
	...props
}: BottomBarProps & { view: ListView }) {
	// The list pane's own query, so that both see the same rows.
	const { data, hasNextPage, isFetching, isFetchNextPageError, fetchNextPage } =
		useItems(view, useListChoice(view));
	const rows = useMemo(
		() => data?.pages.flatMap((page) => page.items) ?? [],
		[data],
	);
	const ids = useMemo(() => rows.map((row) => row.id), [rows]);
	const index = ids.indexOf(props.item.id);
	const nearEnd = index >= 0 && index >= ids.length - 1 - LOAD_AHEAD;
	// A failed page waits, as in the list, for its Try again.
	const canLoadMore = hasNextPage && !isFetchNextPageError && !isFetching;
	useEffect(() => {
		if (nearEnd && canLoadMore) void fetchNextPage();
	}, [nearEnd, canLoadMore, fetchNextPage]);
	const { previous, next } = neighbors(ids, props.item.id);
	const titled = (id: number | null) =>
		id === null
			? null
			: { id, title: rows.find((row) => row.id === id)?.title ?? "" };
	return (
		<BottomBar {...props} previous={titled(previous)} next={titled(next)} />
	);
}

/** An article Previous or Next opens. */
type Neighbor = { id: number; title: string } | null;

function BottomBar({
	item,
	route,
	pane,
	previous,
	next,
}: BottomBarProps & { previous: Neighbor; next: Neighbor }) {
	const hidden = useHiddenOnScroll(pane);
	const neighbor = { previous, next };
	const can = { previous: previous !== null, next: next !== null };
	const open = (step: Step, focus: boolean) => {
		const target = neighbor[step];
		if (target) openStep(route, target.id, step, { focus });
	};
	const hint = useRef<HTMLDivElement>(null);
	usePull(pane, hint, { can, onPull: (step) => open(step, false) });
	// The control pressed to get here keeps the focus.
	const [focus] = useState(() => stepFocus(item.id, can));
	return (
		<>
			{/* Hidden, it is out of reach of the keyboard and screen readers. */}
			<div
				className={styles.bottomBar}
				data-hidden={hidden || undefined}
				inert={hidden}
			>
				<Toolbar label={t("reader.toolbar")} className={styles.bottomTools}>
					<IconButton
						label={t("reader.previous")}
						icon={<ChevronUpIcon />}
						isDisabled={previous === null}
						autoFocus={focus === "previous"}
						onPress={() => open("previous", true)}
					/>
					<StateButtons item={item} />
					<IconButton
						label={t("reader.next")}
						icon={<ChevronDownIcon />}
						isDisabled={next === null}
						autoFocus={focus === "next"}
						onPress={() => open("next", true)}
					/>
				</Toolbar>
			</div>
			{/* The title is announced once the article opens (ReaderPane). */}
			<div ref={hint} className={styles.pull} aria-hidden="true">
				<span className={styles.pullLabel} data-step="previous">
					{previous
						? t("reader.pull.previous", { title: previous.title })
						: t("reader.pull.noPrevious")}
				</span>
				<span className={styles.pullLabel} data-step="next">
					{next
						? t("reader.pull.next", { title: next.title })
						: t("reader.pull.noNext")}
				</span>
			</div>
		</>
	);
}

/** Opens the previous or next article on pulling past the article's top or
    end (pull.ts), loaded with the phone's bar. */
function usePull(
	pane: RefObject<HTMLElement | null>,
	hint: RefObject<HTMLElement | null>,
	target: PullTarget,
) {
	const latest = useRef(target);
	useEffect(() => {
		latest.current = target;
	});
	useEffect(() => {
		const element = pane.current;
		if (!element) return;
		let current = true;
		let stop: (() => void) | undefined;
		import("./pull").then(
			({ listenForPull }) => {
				if (!current) return;
				stop = listenForPull(
					element,
					() => hint.current,
					() => latest.current,
				);
			},
			// Opening the article again retries; the buttons still work.
			() => {},
		);
		return () => {
			current = false;
			stop?.();
		};
	}, [pane, hint]);
}

/** Whether the bottom bar is hidden by the reader's scrolling. */
function useHiddenOnScroll(pane: RefObject<HTMLElement | null>): boolean {
	const [hidden, setHidden] = useState(false);
	const last = useRef(0);
	useEffect(() => {
		const element = pane.current;
		if (!element) return;
		last.current = element.scrollTop;
		const onScroll = () => {
			const top = element.scrollTop;
			const atEnd = top + element.clientHeight >= element.scrollHeight - 1;
			setHidden((was) => barHidden(was, top - last.current, atEnd));
			last.current = top;
		};
		element.addEventListener("scroll", onScroll, { passive: true });
		return () => element.removeEventListener("scroll", onScroll);
	}, [pane]);
	return hidden;
}

/** The open article's shortcuts: `v` opens the original, `m` toggles read,
    `s` star, `+` 👍 and `-` 👎, as the toolbar does. */
export function useArticleShortcuts(item: Item | undefined) {
	const queryClient = useQueryClient();
	const changeState = useChangeState();
	// The state as patched by a key pressed just before, which the article
	// may not show yet.
	const on = (run: (state: KnownState) => StateChange) =>
		item
			? () =>
					changeState(item.id, run(knownState(queryClient, item.id) ?? item))
			: null;
	useShortcut(
		"original",
		item && isWebUrl(item.url)
			? () => window.open(item.url, "_blank", "noopener,noreferrer")
			: null,
	);
	useShortcut(
		"toggleRead",
		on(({ read }) => ({ read: !read })),
	);
	useShortcut(
		"star",
		on(({ starred }) => ({ starred: !starred })),
	);
	useShortcut(
		"like",
		on(({ feedback }) => ({ feedback: feedback === 1 ? null : 1 })),
	);
	useShortcut(
		"dislike",
		on(({ feedback }) => ({ feedback: feedback === -1 ? null : -1 })),
	);
}

/** Star, 👍 and 👎. Each shows at once and rolls back with a toast if it
    fails (features/list/state.ts). */
function StateButtons({ item }: ToolbarProps) {
	const changeState = useChangeState();
	const change = (body: Parameters<typeof changeState>[1]) =>
		changeState(item.id, body);
	return (
		<>
			<IconToggle
				label={t("reader.star")}
				icon={<StarIcon />}
				shortcut="star"
				isSelected={item.starred}
				onChange={(starred) => change({ starred })}
			/>
			<IconToggle
				label={t("reader.like")}
				icon={<ThumbsUpIcon />}
				shortcut="like"
				isSelected={item.feedback === 1}
				onChange={(liked) => change({ feedback: liked ? 1 : null })}
			/>
			<IconToggle
				label={t("reader.dislike")}
				icon={<ThumbsDownIcon />}
				shortcut="dislike"
				isSelected={item.feedback === -1}
				onChange={(disliked) => change({ feedback: disliked ? -1 : null })}
			/>
		</>
	);
}

/** Open original and the ⋯ menu, at the bar's end. */
function EndButtons({ item }: ToolbarProps) {
	const changeState = useChangeState();
	const changeText = useTextChange();
	const onAction = (key: Key) => {
		if (key === "read") changeState(item.id, { read: !item.read });
		if (key === "share") void share(item);
		if (key === "useFeedText" || key === "refetch") changeText(item.id, key);
	};
	return (
		<span className={styles.toolbarEnd}>
			{isWebUrl(item.url) && (
				<IconLink
					label={t("reader.openOriginal")}
					icon={<ExternalLinkIcon />}
					href={item.url}
					shortcut="original"
				/>
			)}
			<MenuTrigger>
				<IconButton label={t("reader.more")} icon={<EllipsisIcon />} />
				<Menu onAction={onAction}>
					<MenuItem id="read">
						{t(item.read ? "reader.markUnread" : "reader.markRead")}
					</MenuItem>
					{isWebUrl(item.url) && (
						<MenuItem id="share">{t("reader.share")}</MenuItem>
					)}
					{textChanges(item, isWebUrl(item.url)).map((change) => (
						<MenuItem key={change} id={change}>
							{t(`reader.${change}`)}
						</MenuItem>
					))}
				</Menu>
			</MenuTrigger>
		</span>
	);
}

/** Shares the original's address: the system share sheet where there is
    one, else Copy link. */
async function share(item: Item) {
	if (navigator.share) {
		try {
			await navigator.share({ title: item.title, url: item.url });
		} catch {
			// Closing the share sheet rejects too, and needs no message.
		}
		return;
	}
	try {
		// The clipboard needs https (or localhost).
		if (!navigator.clipboard) throw new Error("no clipboard");
		await navigator.clipboard.writeText(item.url);
		showToast(t("reader.linkCopied"));
	} catch {
		showToast(t("reader.copyFailed"));
	}
}
