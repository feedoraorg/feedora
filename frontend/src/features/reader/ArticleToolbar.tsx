import { useQueryClient } from "@tanstack/react-query";
import {
	type RefObject,
	useCallback,
	useEffect,
	useLayoutEffect,
	useRef,
	useState,
} from "react";
import type { Key } from "react-aria-components";
import type { FocusMode } from "../../app/focusMode";
import { useEscape, useListLayout } from "../../app/listLayout";
import { goBack, type ListRoute, navigate } from "../../app/router";
import { viewName } from "../../app/title";
import type { Item, StateChange } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { useShortcut } from "../../lib/shortcuts";
import { Bar } from "../../ui/Bar";
import { IconButton, IconLink, IconToggle } from "../../ui/IconButton";
import {
	ArrowLeftIcon,
	ChevronDownIcon,
	ChevronUpIcon,
	EllipsisIcon,
	ExternalLinkIcon,
	HeadphonesIcon,
	MessageIcon,
	SparklesIcon,
	StarIcon,
	ThumbsDownIcon,
	ThumbsUpIcon,
} from "../../ui/icons/icons";
import { Menu, MenuItem, MenuSeparator, MenuTrigger } from "../../ui/Menu";
import { useCategories } from "../categories/categories";
import { canHighlight, showHighlightList } from "../highlights/listing";
import { usePick } from "../list/picks";
import { useShownList } from "../list/shownList";
import { type KnownState, knownState, useChangeState } from "../list/state";
import { canListen } from "../listen/start";
import { DeletePage } from "../pages/DeletePage";
import { savedPageOf } from "../pages/saved";
import { useSavedSearches } from "../search/savedSearches";
import { useSources } from "../sources/useSources";
import { useStatus } from "../status/useStatus";
import { useTopics } from "../topics/topics";
import { BarMiddle, FocusButton, UnreadLeft } from "./BarMiddle";
import { copyText } from "./clipboard";
import { copyMarkdown } from "./copyMarkdown";
import type { PullTarget } from "./pull";
import styles from "./Reader.module.css";
import { barHidden, isWebUrl, neighbors, unreadLeft } from "./reader";
import { openStep, type Step, stepFocus } from "./step";
import { textChanges, useTextChange } from "./textChange";
import { useNeighbors } from "./useNeighbors";

// Within this many articles of the loaded list's end, the next page loads.
const LOAD_AHEAD = 3;

type ToolbarProps = { item: Item };
/** Summarize, Chat and Listen, on an article with text. */
type SummarizeProps = {
	onSummarize: (() => void) | undefined;
	onChat: (() => void) | undefined;
	onListen: (() => void) | undefined;
};
/** The ⋯ menu's Why this article? and Summarize discussion, on an article
    with an HN thread. */
type DiscussionProps = {
	onWhy: () => void;
	onSummarizeDiscussion: (() => void) | undefined;
	/** Translate, Show original or Show translation, and Translate to…;
	    none for an article without text. */
	translation?: TranslationMenu;
};

/** The ⋯ menu's translation items: `label` names the first, which does
    `onToggle`, left out without it. */
export type TranslationMenu = {
	label: string;
	onToggle: (() => void) | undefined;
	onPick: () => void;
};

/** The open article's actions on a wide screen: one bar at the top, laid
    out as the list's header: Focus first where the sidebar button is (Back
    before it in Single pane), the title area, then the actions and ⋯ last.
    On a narrow pane, Summarize, Chat, Listen and Open original move into ⋯
    rather than shrink. */
export function ArticleToolbar({
	item,
	route,
	pane,
	onSummarize,
	onChat,
	onListen,
	onWhy,
	onSummarizeDiscussion,
	translation,
	focus,
}: ToolbarProps &
	SummarizeProps &
	DiscussionProps & {
		route: ListRoute;
		pane: RefObject<HTMLElement | null>;
		focus: FocusMode | null;
	}) {
	const steps = useSteps(item, route);
	const bar = useRef<HTMLElement>(null);
	const isNarrow = useNarrow(bar);
	const actions = { onSummarize, onChat, onListen };
	// Single pane: the article took the list's place, as on a phone.
	const isListLayout = useListLayout();
	const back = useCallback(() => goBack({ ...route, itemId: null }), [route]);
	// Esc closes the reader at every width, after Focus (product §5, Layout).
	useEscape(focus?.isFocused ? null : back);
	return (
		<Bar ref={bar} label={t("reader.toolbar")} className={styles.paneToolbar}>
			{isListLayout && (
				<IconButton
					label={t("reader.back")}
					icon={<ArrowLeftIcon />}
					onPress={back}
				/>
			)}
			{focus && <FocusButton focus={focus} />}
			<StepButton step="previous" steps={steps} />
			<StepButton step="next" steps={steps} />
			<ArticleBarMiddle item={item} route={route} pane={pane} />
			<StateButtons item={item} {...actions} isFolded={isNarrow} />
			<EndButtons
				item={item}
				close={() => navigate({ ...route, itemId: null }, { replace: true })}
				onWhy={onWhy}
				onSummarizeDiscussion={onSummarizeDiscussion}
				translation={translation}
				folded={isNarrow ? actions : null}
			/>
		</Bar>
	);
}

// Under this width the wide bar's eleven 44 px touch buttons leave "12 left"
// no room, as beside the list on a tablet (768 px leaves the reader 388 px).
const NARROW_REM = 40;

/** Whether the bar is too narrow for all its buttons. Measured before the
    first paint, so the buttons never show and then move. */
function useNarrow(bar: RefObject<HTMLElement | null>): boolean {
	const [isNarrow, setNarrow] = useState(false);
	useLayoutEffect(() => {
		const element = bar.current;
		if (!element) return;
		const rem = Number.parseFloat(
			getComputedStyle(document.documentElement).fontSize,
		);
		const measure = () => setNarrow(element.clientWidth < NARROW_REM * rem);
		// At once, before the paint; then on each change of width.
		measure();
		const observer = new ResizeObserver(measure);
		observer.observe(element);
		return () => observer.disconnect();
	}, [bar]);
	return isNarrow;
}

/** "12 left": the unread articles left in the view, in the bar's title
    area. It follows each change of state and the status poll. */
function ViewLeft({ route }: { route: ListRoute }) {
	const left = unreadLeft(route, useStatus().data);
	const view = viewName(
		route,
		useSources().data,
		useSavedSearches().data,
		useTopics().data,
		undefined,
		useCategories().data,
	);
	if (left === null || view === null) return null;
	return <UnreadLeft left={left} view={view} />;
}

/** The bar's title area: "12 left", then the article's title. */
function ArticleBarMiddle({
	item,
	route,
	pane,
}: ToolbarProps & { route: ListRoute; pane: RefObject<HTMLElement | null> }) {
	return (
		<BarMiddle
			left={<ViewLeft route={route} />}
			title={item.title}
			lang={item.lang ?? undefined}
			pane={pane}
		/>
	);
}

/** The phone's top bar: Back to the list, the title area, Open original
    and ⋯. */
export function PhoneTopBar({
	item,
	route,
	pane,
	onWhy,
	onSummarizeDiscussion,
	translation,
}: ToolbarProps &
	DiscussionProps & {
		route: ListRoute;
		pane: RefObject<HTMLElement | null>;
	}) {
	const back = useCallback(() => goBack({ ...route, itemId: null }), [route]);
	// A narrow window with a keyboard: Esc closes the reader here too.
	useEscape(back);
	return (
		<Bar label={t("reader.topBar")}>
			<IconButton
				label={t("reader.back")}
				icon={<ArrowLeftIcon />}
				onPress={back}
			/>
			<ArticleBarMiddle item={item} route={route} pane={pane} />
			<EndButtons
				item={item}
				close={back}
				onWhy={onWhy}
				onSummarizeDiscussion={onSummarizeDiscussion}
				translation={translation}
			/>
		</Bar>
	);
}

type BottomBarProps = ToolbarProps &
	SummarizeProps & {
		route: ListRoute;
		/** The pane that scrolls the article. */
		pane: RefObject<HTMLElement | null>;
	};

/** Previous and Next of the open article: its neighbors in the shown list or
    search results, loading more of them near the end. The control pressed
    to open it keeps the focus. */
function useSteps(item: Item, route: ListRoute) {
	const list = useShownList();
	const articles = list?.articles ?? [];
	const index = articles.findIndex((article) => article.id === item.id);
	const nearEnd = index >= 0 && index >= articles.length - 1 - LOAD_AHEAD;
	const loadMore = list?.loadMore ?? null;
	useEffect(() => {
		if (nearEnd && loadMore) loadMore();
	}, [nearEnd, loadMore]);
	// Opened by its URL, the article may not be in the list.
	const around = useNeighbors(route, item.id, list !== null && index < 0);
	const neighbor = around ?? neighbors(articles, item.id);
	const can = {
		previous: neighbor.previous !== null,
		next: neighbor.next !== null,
	};
	// The step pressed to open this article, whatever lies beyond it: the
	// neighbors of an article the list doesn't hold come a moment later.
	const [pressed] = useState(() =>
		stepFocus(item.id, { previous: true, next: true }),
	);
	const other = pressed === "next" ? "previous" : "next";
	const focus = pressed && (can[pressed] ? pressed : can[other] ? other : null);
	// j and k, which the list leaves to the reader then.
	useShortcut("next", around ? () => open("next", false) : null);
	useShortcut("previous", around ? () => open("previous", false) : null);
	const open = (step: Step, pressed: boolean) => {
		const target = neighbor[step];
		if (target) openStep(route, target.id, step, { focus: pressed });
	};
	return { neighbor, can, focus, open };
}

type Steps = ReturnType<typeof useSteps>;

/** Previous or Next. */
function StepButton({ step, steps }: { step: Step; steps: Steps }) {
	const button = useRef<HTMLButtonElement>(null);
	const wantsFocus = steps.focus === step;
	// Enabled after it mounted, once the neighbors came: autoFocus is too early.
	useEffect(() => {
		if (wantsFocus && document.activeElement === document.body)
			button.current?.focus();
	}, [wantsFocus]);
	return (
		<IconButton
			ref={button}
			label={t(`reader.${step}`)}
			icon={step === "next" ? <ChevronDownIcon /> : <ChevronUpIcon />}
			shortcut={step}
			isDisabled={!steps.can[step]}
			autoFocus={steps.focus === step}
			onPress={() => steps.open(step, true)}
		/>
	);
}

/** The phone's bottom bar: Previous, the state toggles and Next. It hides
    while the article scrolls on, and comes back on scrolling up. Pulling
    past the article's end or top opens the next or previous article too,
    and so does double-tapping the right or left half of its text. */
export function PhoneBottomBar({
	item,
	route,
	pane,
	onSummarize,
	onChat,
	onListen,
}: BottomBarProps) {
	const hidden = useHiddenOnScroll(pane);
	const steps = useSteps(item, route);
	const { previous, next } = steps.neighbor;
	const hint = useRef<HTMLDivElement>(null);
	useGestures(pane, hint, {
		can: steps.can,
		onPull: (step) => steps.open(step, false),
	});
	return (
		<>
			{/* Hidden, it is out of reach of the keyboard and screen readers. */}
			<div
				className={styles.bottomBar}
				data-hidden={hidden || undefined}
				inert={hidden}
			>
				<Bar label={t("reader.toolbar")} edge="bottom">
					<StepButton step="previous" steps={steps} />
					<StateButtons
						item={item}
						onSummarize={onSummarize}
						onChat={onChat}
						onListen={onListen}
					/>
					<StepButton step="next" steps={steps} />
				</Bar>
			</div>
			{/* The title is announced once the article opens (ReaderPane). */}
			<div ref={hint} className={styles.pull} aria-hidden="true">
				<span className={styles.pullLabel} data-step="previous">
					<ChevronUpIcon />
					<span className={styles.pullTitle}>
						{previous
							? t("reader.pull.previous", { title: previous.title })
							: t("reader.pull.noPrevious")}
					</span>
				</span>
				<span className={styles.pullLabel} data-step="next">
					<ChevronDownIcon />
					<span className={styles.pullTitle}>
						{next
							? t("reader.pull.next", { title: next.title })
							: t("reader.pull.noNext")}
					</span>
				</span>
			</div>
		</>
	);
}

// How long the label says there is no article that way, after a double-tap.
const NONE_SHOWN = 1500;

/** Opens the previous or next article on pulling past the article's top or
    end (pull.ts) or on double-tapping its text (doubleTap.ts), both loaded
    with the phone's bar. */
function useGestures(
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
		const stops: (() => void)[] = [];
		let hide: ReturnType<typeof setTimeout> | undefined;
		// The pull's label, unfilled, as when pulling where there is nothing.
		const showNone = (step: Step) => {
			const shown = hint.current;
			if (!shown) return;
			clearTimeout(hide);
			shown.dataset.pull = step;
			shown.style.setProperty("--pull", "0");
			shown.removeAttribute("data-armed");
			hide = setTimeout(() => shown.removeAttribute("data-pull"), NONE_SHOWN);
		};
		// A new touch takes the label over, for a pull or another double-tap.
		const keepLabel = () => clearTimeout(hide);
		element.addEventListener("touchstart", keepLabel, { passive: true });
		Promise.all([import("./pull"), import("./doubleTap")]).then(
			([{ listenForPull }, { listenForDoubleTap }]) => {
				if (!current) return;
				stops.push(
					listenForPull(
						element,
						() => hint.current,
						() => latest.current,
					),
					listenForDoubleTap(element, () => ({
						can: latest.current.can,
						onTap: latest.current.onPull,
						onNone: showNone,
					})),
				);
			},
			// Opening the article again retries; the buttons still work.
			() => {},
		);
		return () => {
			current = false;
			clearTimeout(hide);
			element.removeEventListener("touchstart", keepLabel);
			for (const stop of stops) stop();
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
    `s` star, `p` pick, `+` 👍 and `-` 👎, as the toolbar does. */
export function useArticleShortcuts(item: Item | undefined) {
	const queryClient = useQueryClient();
	const changeState = useChangeState();
	const pick = usePick();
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
		"pick",
		item
			? () => pick(item.id, !(knownState(queryClient, item.id) ?? item).picked)
			: null,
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

/** Star, 👍 and 👎, each shown at once and rolled back with a toast if it
    fails (features/list/state.ts), then Summarize, Chat and Listen: two
    groups, set apart on a wide bar. Folded, the second is in ⋯ instead. */
function StateButtons({
	item,
	onSummarize,
	onChat,
	onListen,
	isFolded = false,
}: ToolbarProps & SummarizeProps & { isFolded?: boolean }) {
	const changeState = useChangeState();
	const change = (body: Parameters<typeof changeState>[1]) =>
		changeState(item.id, body);
	return (
		<>
			<span className={styles.group}>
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
			</span>
			{!isFolded && (
				<span className={styles.group}>
					<IconButton
						label={t("reader.summarize")}
						icon={<SparklesIcon />}
						shortcut="summarize"
						isDisabled={!onSummarize}
						onPress={onSummarize}
					/>
					<IconButton
						label={t("reader.chat")}
						icon={<MessageIcon />}
						shortcut="chat"
						isDisabled={!onChat}
						onPress={onChat}
					/>
					{/* Not there where the browser can't read aloud. */}
					{canListen() && (
						<IconButton
							label={t("reader.listen")}
							icon={<HeadphonesIcon />}
							shortcut="listen"
							isDisabled={!onListen}
							onPress={onListen}
						/>
					)}
				</span>
			)}
		</>
	);
}

/** Open original and the ⋯ menu, at the bar's end. `close` closes the
    reader, as Back does on a phone, once its saved page is deleted.
    `folded`: the actions a narrow bar moves to the top of ⋯, with Open
    original. */
function EndButtons({
	item,
	close,
	onWhy,
	onSummarizeDiscussion,
	translation,
	folded = null,
}: ToolbarProps &
	DiscussionProps & { close: () => void; folded?: SummarizeProps | null }) {
	const changeState = useChangeState();
	const pick = usePick();
	const changeText = useTextChange();
	const timeZone = useStatus().data?.time_zone ?? "UTC";
	const savedPage = savedPageOf(item, useSources().data);
	const [isDeleting, setDeleting] = useState(false);
	// An article whose address is its audio or video file has no page to read.
	const changes = textChanges(
		item,
		isWebUrl(item.url) && item.media?.url !== item.url,
	);
	// Those saved: one on its way to the server isn't listed yet.
	const highlights = item.highlights.filter((each) => each.id > 0).length;
	const onAction = (key: Key) => {
		if (key === "read") changeState(item.id, { read: !item.read });
		if (key === "pick") pick(item.id, !item.picked);
		if (key === "deletePage") setDeleting(true);
		if (key === "share") void share(item);
		if (key === "copyMarkdown") void copyMarkdown(item, timeZone);
		if (key === "highlights") showHighlightList(item.id);
		if (key === "summarizeDiscussion") onSummarizeDiscussion?.();
		if (key === "translate") translation?.onToggle?.();
		if (key === "translateTo") translation?.onPick();
		if (key === "similar")
			navigate({ view: "similar", id: item.id, itemId: null });
		if (key === "why") onWhy();
		if (key === "useFeedText" || key === "refetch") changeText(item.id, key);
		if (key === "summarize") folded?.onSummarize?.();
		if (key === "chat") folded?.onChat?.();
		if (key === "listen") folded?.onListen?.();
	};
	return (
		<span className={styles.toolbarEnd}>
			{isWebUrl(item.url) && !folded && (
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
					{folded && (
						<>
							<MenuItem id="summarize" isDisabled={!folded.onSummarize}>
								{t("reader.summarize")}
							</MenuItem>
							<MenuItem id="chat" isDisabled={!folded.onChat}>
								{t("reader.chat")}
							</MenuItem>
							{canListen() && (
								<MenuItem id="listen" isDisabled={!folded.onListen}>
									{t("reader.listen")}
								</MenuItem>
							)}
							{isWebUrl(item.url) && (
								<MenuItem
									id="original"
									href={item.url}
									target="_blank"
									rel="noopener noreferrer"
								>
									{t("reader.openOriginal")}
								</MenuItem>
							)}
							<MenuSeparator />
						</>
					)}
					<MenuItem id="read">
						{t(item.read ? "reader.markUnread" : "reader.markRead")}
					</MenuItem>
					<MenuItem id="pick">
						{t(item.picked ? "reader.unpick" : "reader.pick")}
					</MenuItem>
					{isWebUrl(item.url) && (
						<MenuItem id="share">{t("reader.share")}</MenuItem>
					)}
					<MenuItem id="copyMarkdown">{t("reader.copyMarkdown")}</MenuItem>
					{highlights > 0 && canHighlight() && (
						<MenuItem id="highlights">
							{t("highlights.inMenu", { count: highlights })}
						</MenuItem>
					)}
					{/* What Feedora knows about it, then what changes its text. */}
					<MenuSeparator />
					<MenuItem id="similar">{t("reader.similar")}</MenuItem>
					<MenuItem id="why">{t("reader.why")}</MenuItem>
					{onSummarizeDiscussion && (
						<MenuItem id="summarizeDiscussion">
							{t("reader.summarizeDiscussion")}
						</MenuItem>
					)}
					{translation?.onToggle && (
						<MenuItem id="translate">{translation.label}</MenuItem>
					)}
					{translation && (
						<MenuItem id="translateTo">{t("reader.translateTo")}</MenuItem>
					)}
					{(changes.length > 0 || savedPage) && <MenuSeparator />}
					{changes.map((change) => (
						<MenuItem key={change} id={change}>
							{t(`reader.${change}`)}
						</MenuItem>
					))}
					{savedPage && (
						<MenuItem id="deletePage">{t("pages.delete")}</MenuItem>
					)}
				</Menu>
			</MenuTrigger>
			{isDeleting && savedPage && (
				<DeletePage
					item={item}
					staysIn={savedPage.staysIn}
					onClose={() => setDeleting(false)}
					onDeleted={close}
				/>
			)}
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
	await copyText(item.url, t("reader.linkCopied"));
}
