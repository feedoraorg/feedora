import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
	Fragment,
	lazy,
	memo,
	type ReactNode,
	type RefObject,
	Suspense,
	useCallback,
	useDeferredValue,
	useEffect,
	useLayoutEffect,
	useMemo,
	useRef,
	useState,
} from "react";
import { useLocale } from "react-aria-components";
import type { FocusMode } from "../../app/focusMode";
import { type ReaderPhase, useKept } from "../../app/readerPhase";
import { type ListRoute, routeUrl, useBackClosable } from "../../app/router";
import { api, retryServerErrors } from "../../lib/api";
import type { ArticleTranslation, Item } from "../../lib/apiTypes";
import { useCjkFont } from "../../lib/cjkFonts";
import { IS_DEMO } from "../../lib/demo";
import { listOf, t } from "../../lib/i18n";
import { whenIdle } from "../../lib/idle";
import { useMediaQuery } from "../../lib/media";
import { sendReadingTime, startReadingTimer } from "../../lib/readingTimer";
import { ShortcutsOff, useShortcut } from "../../lib/shortcuts";
import { formatDate, readingMinutes } from "../../lib/time";
import { BackToTop } from "../../ui/BackToTop";
import { Bar } from "../../ui/Bar";
import { LinkButton } from "../../ui/Button";
import { Notice } from "../../ui/Card";
import { ImageViewer } from "../../ui/ImageViewer";
import {
	AlertIcon,
	ClockIcon,
	FileTextIcon,
	GlobeIcon,
	LockIcon,
} from "../../ui/icons/icons";
import { Link } from "../../ui/Link";
import { isChangingHighlights } from "../highlights/pending";
import { itemKey, patchItems } from "../list/items";
import { isChangingState, useChangeState } from "../list/state";
import { canListen, listenTo } from "../listen/start";
import { pausePlayer, play } from "../player/player";
import { useSettings } from "../settings/useSettings";
import { SourceIcon } from "../sources/SourceIcon";
import { sourceName, withSender } from "../sources/sources";
import { useSources } from "../sources/useSources";
import { isNetworkError } from "../status/status";
import { languageName, outputTag } from "../summary/summary";
import { useSummarize } from "../summary/useSummarize";
import { ArticleTopics } from "../topics/ArticleTopics";
import { TranslationLine } from "../translation/TranslationLine";
import {
	offersTranslation,
	shownTranslation,
	writingDirection,
	writtenSoFar,
} from "../translation/translation";
import { useTranslate } from "../translation/useTranslate";
import {
	ArticleToolbar,
	PhoneBottomBar,
	PhoneTopBar,
	type TranslationMenu,
	useArticleShortcuts,
} from "./ArticleToolbar";
import { copyText } from "./clipboard";
import { MediaFile } from "./MediaFile";
import styles from "./Reader.module.css";
import {
	discussions,
	isWebUrl,
	loadMarkdown,
	markdownLabels,
	markdownModule,
	type Note,
	textNote,
} from "./reader";
import { useRevealCard } from "./revealCard";
import { StoryList } from "./StoryList";
import { SummaryTabs, useSummaryTab } from "./SummaryTabs";
import { forgetStep, stepOf } from "./step";
import { WhyDialog } from "./WhyDialog";

// Its own chunk, loaded when the chat first opens, and before that once the
// browser is idle (architecture §14).
const loadChat = () => import("../chat/ChatDrawer");
const ChatDrawer = lazy(() =>
	loadChat().then((module) => ({ default: module.ChatDrawer })),
);

// Its own chunk, loaded with the first article's text and before that once
// the browser is idle: the initial bundle has no room for it.
const loadHighlights = () => import("../highlights/HighlightLayer");
const HighlightLayer = lazy(() =>
	loadHighlights().then((module) => ({ default: module.HighlightLayer })),
);

// Its own chunk, loaded when Translate to… is first chosen: its select is
// in no other chunk the reader loads.
const TranslateDialog = lazy(() =>
	import("../translation/TranslateDialog").then((module) => ({
		default: module.TranslateDialog,
	})),
);

// Built on use, not at load: the interface language's catalog loads after
// this module (lib/language.ts).
const COPIED_FOR = 2000;
// One pane at a time, as in Shell.module.css: the toolbar is split in two.
const PHONE = "(width < 768px)";
// The pending reset of each Copy button that shows "Copied".
const timers = new WeakMap<Element, ReturnType<typeof setTimeout>>();

export type ReaderPaneProps = {
	/** The view the article opened from: Previous, Next and Back follow it. */
	route: ListRoute;
	timeZone: string;
	/** Focus, where it applies: the toolbar's button toggles it. */
	focus: FocusMode | null;
	/** Closing, it keeps showing the article it had, out of reach. */
	phase: ReaderPhase;
	className?: string;
	/** The frame around what it shows (Shell.module.css). */
	frameClassName?: string;
};

/** The reader pane: the open article, or a hint to pick one. */
export function ReaderPane({
	route,
	timeZone,
	focus,
	phase,
	className,
	frameClassName,
}: ReaderPaneProps) {
	const shown = useKept(route.itemId === null ? null : route, phase, routeUrl);
	const itemId = shown?.itemId ?? null;
	const isClosing = phase === "closing";
	// The list's selection paints first; the article renders after it, as a
	// transition, so that a long article doesn't delay the click's feedback.
	const shownId = useDeferredValue(itemId);

	// Loaded while the browser is idle, so that the first article opens at once.
	useEffect(
		() =>
			whenIdle(() => {
				void loadMarkdown().catch(() => {});
				void loadChat().catch(() => {});
				void loadHighlights().catch(() => {});
			}),
		[],
	);
	const pane = useRef<HTMLElement>(null);
	// Always mounted, so that screen readers announce what appears in it.
	const status = useRef<HTMLParagraphElement>(null);
	const announce = useCallback((text: string) => {
		if (status.current) status.current.textContent = text;
	}, []);

	return (
		<section
			ref={pane}
			className={`${className ?? ""} ${styles.pane}`}
			aria-label={t("pane.reader")}
			data-pane="reader"
		>
			<p ref={status} role="status" className={styles.announce} />
			<ShortcutsOff value={isClosing}>
				<div className={frameClassName} inert={isClosing}>
					<Fragment key={shownId ?? "none"}>
						{/* With nothing open, the pane doesn't show (Shell.module.css). */}
						{shownId === null ? null : (
							<Article
								route={{ ...(shown ?? route), itemId: shownId }}
								id={shownId}
								timeZone={timeZone}
								pane={pane}
								announce={announce}
								focus={focus}
							/>
						)}
					</Fragment>
				</div>
			</ShortcutsOff>
			<BackToTop />
		</section>
	);
}

/** Announces a translation's start and, once written and shown, its end,
    as its notice says them: once each, as the notice changes too often to
    be a live region. A failure's notice is an alert of its own. `lang` is
    the original's. */
function useAnnounceTranslation(
	translate: ReturnType<typeof useTranslate>,
	lang: string | null,
	announce: (text: string) => void,
) {
	const { target, chosen } = translate;
	const isWriting = translate.run?.status === "streaming";
	const wasWriting = useRef(false);
	useEffect(() => {
		const was = wasWriting.current;
		wasWriting.current = isWriting;
		if (!target || was === isWriting) return;
		const named = (tag: string) =>
			languageName(tag, document.documentElement.lang);
		if (isWriting) {
			announce(t("translation.writing", { language: named(target.tag) }));
		} else if (chosen === target.tag) {
			announce(
				lang
					? t("translation.from", { language: named(lang) })
					: t("translation.to", { language: named(target.tag) }),
			);
		}
	}, [isWriting, target, chosen, lang, announce]);
}

/** Announces the title of an article opened by Previous or Next, once it
    has loaded. */
function useAnnounceStep(
	id: number,
	item: Item | undefined,
	failed: boolean,
	announce: (text: string) => void,
) {
	useEffect(() => {
		if (!item && !failed) return;
		if (item && stepOf(id)) announce(item.title);
		forgetStep(id);
	}, [id, item, failed, announce]);
}

// How often the open article is asked again while its text is still to be
// extracted, so that the text shows once it is, without reopening it.
const PENDING_TEXT_POLL_MS = 5_000;

/** The article, as the reader shows it; not asked while `enabled` is false.
    `staleTime`: how long a loaded one is kept without asking again.
    `untilExtracted`: asked again while its text is still to be extracted
    (only while the tab is in view). */
export function useItem(
	id: number,
	{ enabled = true, staleTime = 0, untilExtracted = false } = {},
) {
	const queryClient = useQueryClient();
	return useQuery({
		enabled,
		staleTime,
		queryKey: itemKey(id),
		queryFn: ({ signal }) => {
			// While a change of its state is on its way, the copy shown stays:
			// an answer loaded now may predate the change and undo it.
			const shown = queryClient.getQueryData<Item>(itemKey(id));
			if (
				shown &&
				(isChangingState(queryClient, id) || isChangingHighlights(id))
			)
				return shown;
			return api("get", "/api/items/{item_id}", {
				signal,
				path: { item_id: id },
			});
		},
		retry: retryServerErrors,
		refetchOnWindowFocus: false,
		// Not after a failed load: an article merged into another one meanwhile
		// is gone for good.
		refetchInterval: (query) =>
			untilExtracted &&
			query.state.status === "success" &&
			query.state.data?.content_from === null &&
			!query.state.data.text_removed
				? PENDING_TEXT_POLL_MS
				: false,
	});
}

/** Marks the article read once it is open, at once in every list. Decided
    once, as it first loads: Mark as unread then keeps it unread. */
function useMarkReadOnOpen(item: Item | undefined) {
	const changeState = useChangeState();
	const queryClient = useQueryClient();
	const decided = useRef(false);
	useEffect(() => {
		if (!item || decided.current) return;
		decided.current = true;
		if (item.read) return;
		changeState(
			item.id,
			{ read: true, read_via: "open" },
			{ failed: t("reader.markReadFailed") },
		);
		// The server reads its whole story: the other articles' rows too, and
		// their entries in this article's story.
		const unread = item.story.filter((member) => !member.read);
		if (unread.length > 0) {
			patchItems(
				queryClient,
				unread.map((member) => member.id),
				{ read: true },
			);
			queryClient.setQueryData<Item>(itemKey(item.id), (cached) =>
				cached
					? {
							...cached,
							story: cached.story.map((member) => ({
								...member,
								read: true,
							})),
						}
					: cached,
			);
		}
	}, [item, changeState, queryClient]);
}

/** Records the active reading time while the article is open. */
function useReadingTime(item: Item | undefined) {
	const id = item?.id;
	useEffect(() => {
		if (id === undefined) return;
		return startReadingTimer(document, (seconds) =>
			sendReadingTime(id, seconds),
		);
	}, [id]);
}

type ArticleProps = {
	route: ListRoute;
	id: number;
	timeZone: string;
	pane: RefObject<HTMLElement | null>;
	announce: (text: string) => void;
	focus: FocusMode | null;
};

function Article({ route, id, timeZone, pane, announce, focus }: ArticleProps) {
	const { locale } = useLocale();
	const isPhone = useMediaQuery(PHONE);
	const query = useItem(id, { untilExtracted: true });
	const translate = useTranslate(id, query.data?.lang ?? null);
	const [isPickingLanguage, setPickingLanguage] = useState(false);
	// The article as shown: its translation, or the one being written, in
	// place of its title, text and language (product §6, Translation).
	const item = useShownItem(query.data, translate);
	useMarkReadOnOpen(item);
	useReadingTime(item);
	useArticleShortcuts(item);
	useAnnounceStep(id, item, query.isError, announce);
	useAnnounceTranslation(translate, query.data?.lang ?? null, announce);
	const summarize = useSummarize(id);
	const tab = useSummaryTab();
	const discussionSummary = useSummarize(id, "discussion");
	const reveal = useRevealCard(pane);
	// Focused when the story section goes away under the focus.
	const title = useRef<HTMLHeadingElement>(null);
	// Its tab selected, to show what it writes, and scrolled to from the
	// toolbar. Without text there is nothing to summarize. The demo only shows
	// the summary it has.
	const canSummarize = IS_DEMO ? item?.summary : item?.text;
	const onSummarize = canSummarize
		? () => {
				tab.pick("summary");
				if (!IS_DEMO) summarize.start();
				reveal.request();
			}
		: undefined;
	useShortcut("summarize", onSummarize ?? null);
	// Pressed in its tab, which is in view already.
	const summarizeArticle = item?.text
		? () => {
				tab.pick("summary");
				summarize.start();
			}
		: undefined;
	const summarizeDiscussion = item?.has_discussion
		? () => {
				tab.pick("discussion");
				discussionSummary.start();
			}
		: undefined;
	// Coming back from a link in the chat, as Change model, reopens it.
	const chat = useBackClosable("chat");
	const [hasChat, setHasChat] = useState(chat.isOpen);
	const onChat = item?.text
		? () => {
				setHasChat(true);
				chat.onOpenChange(true);
			}
		: undefined;
	useShortcut("chat", chat.isOpen ? null : (onChat ?? null));
	// The article's text, its summary's and its discussion's, each read on
	// its own (features/listen).
	const listen = canListen()
		? {
				key: `item-${id}`,
				title: item?.title ?? "",
				href: routeUrl({ ...route, itemId: id }),
			}
		: null;
	const onListen = listen && item?.text ? () => listenTo(listen) : undefined;
	useShortcut("listen", onListen ?? null);
	const settings = useSettings().data;
	const outputLang = outputTag(settings);
	// Another article starts at the top.
	useLayoutEffect(() => {
		if (pane.current) pane.current.scrollTop = 0;
	}, [pane]);
	const cjk = useCjkFont(
		item ? `${item.title}\n${item.text ?? ""}` : "",
		item?.lang,
	);
	const sources = useSources().data;
	// The body as last rendered, which highlights are found in again.
	const [rendered, setRendered] = useState<{ element: HTMLElement } | null>(
		null,
	);
	const onRender = useCallback(
		(element: HTMLElement) => setRendered({ element }),
		[],
	);
	const [isAskingWhy, setAskingWhy] = useState(false);
	const onWhy = () => setAskingWhy(true);
	useShortcut("why", item && !isAskingWhy ? onWhy : null);

	if (!item) {
		// A lost connection shows its banner and loads the article once back.
		return query.isError && !isNetworkError(query.error) ? (
			<div className={styles.content}>
				<Notice role="alert" icon={<AlertIcon />}>
					{query.error.message}
				</Notice>
			</div>
		) : (
			// The toolbar's place, so that nothing moves once the article loads.
			<Bar />
		);
	}
	const [first, ...others] = item.sources;
	const firstSource = sources?.find((source) => source.id === first?.id);
	const nameOf = (source: {
		id: number;
		title: string;
		sender?: string | null;
	}) => {
		const known = sources?.find((s) => s.id === source.id);
		return withSender(known ? sourceName(known) : source.title, source);
	};
	const threads = discussions(item);
	const note = textNote(item);
	const lang = item.lang ?? undefined;
	const original = query.data ?? item;
	// A translation, shown or being written, has its language's direction;
	// the original's is found in its text.
	const dir =
		item.lang && item.lang !== original.lang
			? writingDirection(item.lang)
			: "auto";
	const shown =
		translate.run?.status === "streaming"
			? null
			: shownTranslation(original.translations, translate.chosen);
	const translation: TranslationMenu | undefined = original.text
		? {
				...translationToggle(original, shown, outputLang, translate),
				onPick: () => setPickingLanguage(true),
			}
		: undefined;
	return (
		<>
			{isPhone ? (
				<PhoneTopBar
					item={item}
					route={route}
					pane={pane}
					onWhy={onWhy}
					translation={translation}
				/>
			) : (
				<ArticleToolbar
					item={item}
					route={route}
					onSummarize={onSummarize}
					onWhy={onWhy}
					translation={translation}
					onChat={onChat}
					onListen={onListen}
					focus={focus}
					pane={pane}
				/>
			)}
			<article className={styles.article} data-cjk={cjk}>
				<header>
					{first && (
						<p className={styles.sources}>
							{firstSource && (
								<SourceIcon
									kind={firstSource.kind}
									src={firstSource.icon_url}
								/>
							)}
							<strong dir="auto">{nameOf(first)}</strong>
							{others.length > 0 && (
								<span>
									{t("reader.alsoOn", {
										sources: listOf(others.map(nameOf)),
									})}
								</span>
							)}
						</p>
					)}
					<h2
						ref={title}
						id={listen ? `${listen.key}-title` : undefined}
						tabIndex={-1}
						className={styles.title}
						lang={lang}
						dir={dir}
					>
						{item.title}
					</h2>
					<p className={styles.meta}>
						<time dateTime={item.listed_at}>
							{formatDate(item.listed_at, timeZone, locale)}
						</time>
						{item.expected_seconds > 0 && (
							<span>
								{t("reader.minutes", {
									count: readingMinutes(item.expected_seconds),
								})}
							</span>
						)}
						{threads.map((thread) => (
							<Link
								key={thread.site}
								href={thread.url}
								isExternal
								className={styles.link}
							>
								{t("reader.discussion", { site: thread.site })}
							</Link>
						))}
					</p>
					<ArticleTopics item={item} />
				</header>
				{/* What the app adds, as cards in one order (product §5, App
				    cards): notices, its story, the article's media, then the
				    summaries, last before the text. */}
				<div className={styles.extras}>
					<TranslationLine
						item={original}
						translate={translate}
						shown={shown}
						highlights={original.highlights.length}
						timeZone={timeZone}
						onAction={() => title.current?.focus()}
					/>
					{note && (
						<Notice
							icon={noteIcon(note)}
							action={
								isWebUrl(item.url) && (
									<LinkButton href={item.url} isExternal>
										{t("reader.openOriginal")}
									</LinkButton>
								)
							}
						>
							{t(`reader.note.${note}`)}
						</Notice>
					)}
					<StoryList
						itemId={item.id}
						members={item.story}
						route={route}
						sources={sources}
						nameOf={nameOf}
						onAlone={() => title.current?.focus()}
					/>
					{item.media && (
						<MediaFile media={item.media} title={item.title} itemId={item.id} />
					)}
					<SummaryTabs
						item={item}
						summarize={summarize}
						discussionSummary={discussionSummary}
						tab={tab}
						onSummarize={summarizeArticle}
						onSummarizeDiscussion={summarizeDiscussion}
						section={reveal.card}
						listen={listen}
						lang={outputLang}
						timeZone={timeZone}
					/>
				</div>
				{translate.run?.status === "streaming" &&
				translate.target &&
				translate.sources ? (
					<TranslatingText
						translate={translate}
						sources={translate.sources}
						tag={translate.target.tag}
						original={original}
						players={location.hostname}
					/>
				) : (
					item.text && (
						<ArticleBody
							markdown={item.text}
							url={item.url}
							itemId={item.id}
							title={item.title}
							players={location.hostname}
							lang={lang}
							dir={dir}
							listen={listen?.key}
							listenTitle={listen ? `${listen.key}-title` : undefined}
							onRender={onRender}
						/>
					)
				)}
			</article>
			{original.text && (
				<Suspense>
					<HighlightLayer
						item={original}
						rendered={rendered}
						isTranslated={item !== original}
						pane={pane}
						announce={announce}
						onShowOriginal={shown ? () => translate.choose(null) : undefined}
					/>
				</Suspense>
			)}
			{isPhone && (
				<PhoneBottomBar
					item={item}
					route={route}
					pane={pane}
					onSummarize={onSummarize}
					onChat={onChat}
					onListen={onListen}
				/>
			)}
			{hasChat && (
				<Suspense>
					<ChatDrawer
						item={item}
						lang={outputLang}
						isOpen={chat.isOpen}
						onOpenChange={chat.onOpenChange}
					/>
				</Suspense>
			)}
			<WhyDialog
				itemId={item.id}
				isOpen={isAskingWhy}
				onOpenChange={setAskingWhy}
			/>
			{isPickingLanguage && (
				<Suspense>
					<TranslateDialog
						isOpen
						onOpenChange={setPickingLanguage}
						preset={outputLang}
						own={original.lang || null}
						onTranslate={translate.start}
					/>
				</Suspense>
			)}
		</>
	);
}

/** The article with the translation shown, or the one being written, in
    place of its title, text and language; as it is without one. */
function useShownItem(
	item: Item | undefined,
	translate: ReturnType<typeof useTranslate>,
): Item | undefined {
	const { run, parts, target, chosen } = translate;
	const writing = run?.status === "streaming" ? run.text : null;
	return useMemo(() => {
		if (!item) return item;
		if (writing !== null && target) {
			// The original, in its language, until the first part is written.
			const text = writtenSoFar(parts, writing);
			return text
				? {
						...item,
						title: parts[0]?.title ?? item.title,
						text,
						lang: target.tag,
					}
				: item;
		}
		const shown =
			run?.status === "streaming"
				? null
				: shownTranslation(item.translations, chosen);
		return shown
			? { ...item, title: shown.title, text: shown.text, lang: shown.lang }
			: item;
	}, [item, run, writing, parts, target, chosen]);
}

/** The article while its translation is written, in place (product §6,
    Translation): the runs written so far, each fading in as it comes, the
    one being written, then the original's rest, muted, in its language. A
    run keeps its element from its first words to its stored text, so it
    fades in once. */
function TranslatingText({
	translate,
	sources,
	tag,
	original,
	players,
}: {
	translate: ReturnType<typeof useTranslate>;
	sources: string[];
	tag: string;
	original: Item;
	players: string;
}) {
	const { parts, run } = translate;
	const writing = run?.status === "streaming" ? run.text : "";
	// The first run's deltas start with the title, which shows above.
	const current =
		parts.length > 0 ? writing : writing.replace(/^# [^\n]*\n?/, "");
	const runs = [
		...parts.map((part) => part.text),
		...(current.trim() ? [current] : []),
	];
	const rest = sources.slice(runs.length).join("\n");
	const body = (markdown: string, lang: string | undefined, dir: Dir) => (
		<ArticleBody
			markdown={markdown}
			url={original.url}
			itemId={original.id}
			title={original.title}
			players={players}
			lang={lang}
			dir={dir}
		/>
	);
	const dir = writingDirection(tag);
	return (
		<div className={styles.translating}>
			{runs.map((text, index) => (
				// biome-ignore lint/suspicious/noArrayIndexKey: a run's place is its identity.
				<div key={index} className={styles.arriving}>
					{body(text, tag, dir)}
				</div>
			))}
			{rest && (
				<div className={styles.pending}>
					{body(rest, original.lang ?? undefined, "auto")}
				</div>
			)}
		</div>
	);
}

type Dir = "rtl" | "ltr" | "auto";

/** The ⋯ menu's first translation item: Show original while a translation
    shows, Show translation when one is hidden, else Translate to the AI
    output language when the article is in another. */
function translationToggle(
	item: Item,
	shown: ArticleTranslation | null,
	outputLang: string | undefined,
	translate: ReturnType<typeof useTranslate>,
): Omit<TranslationMenu, "onPick"> {
	if (shown) {
		return {
			label: t("reader.showOriginal"),
			onToggle: () => translate.choose(null),
		};
	}
	if (item.translations.length > 0) {
		return {
			label: t("reader.showTranslation"),
			onToggle: () => translate.choose(undefined),
		};
	}
	if (!outputLang || !offersTranslation(item, outputLang)) {
		return { label: "", onToggle: undefined };
	}
	return {
		label: t("reader.translateInto", {
			language: languageName(outputLang, document.documentElement.lang),
		}),
		isDisabled: IS_DEMO,
		onToggle: () => translate.start({ language: null, tag: outputLang }),
	};
}

/** The platform's player a card's Play asks for (architecture §14), on the
    address the renderer rebuilt, sandboxed; it takes the Play's place, above
    the card. */
function platformFrame(play: HTMLElement): HTMLIFrameElement {
	const frame = document.createElement("iframe");
	frame.src = play.dataset.player ?? "";
	frame.title = play.dataset.title ?? "";
	frame.setAttribute(
		"sandbox",
		"allow-scripts allow-same-origin allow-presentation allow-popups",
	);
	frame.allow = "autoplay; fullscreen; picture-in-picture; encrypted-media";
	frame.allowFullscreen = true;
	// YouTube refuses to play without the app's origin as referrer.
	frame.referrerPolicy = "strict-origin";
	frame.dataset.kind = play.dataset.kind === "audio" ? "audio" : "video";
	return frame;
}

type ArticleBodyProps = {
	markdown: string;
	url: string;
	/** The article's, for an audio file its text plays in the bar. */
	itemId: number;
	title: string;
	/** The app's host name, which some platforms' players need. */
	players: string;
	lang?: string;
	dir: Dir;
	/** Names the text for Listen (features/listen). */
	listen?: string;
	/** The id of the title Listen reads first. */
	listenTitle?: string;
	/** Told each time the text is rendered (features/highlights). */
	onRender?: (element: HTMLElement) => void;
};

/** The article's text, rendered once: the HTML string is inserted as is, not
    turned into React elements. Its Copy buttons and images share one
    listener; an image opens full size, and one that fails to load leaves its
    alt text. */
const ArticleBody = memo(function ArticleBody({
	markdown,
	url,
	itemId,
	title,
	players,
	lang,
	dir,
	listen,
	listenTitle,
	onRender,
}: ArticleBodyProps) {
	const [module, setModule] = useState(markdownModule);
	const [failed, setFailed] = useState(false);
	const body = useRef<HTMLDivElement>(null);
	const [image, setImage] = useState<{ src: string; alt: string } | null>(null);
	const { isOpen: imageOpen, onOpenChange: setImageOpen } = useBackClosable();

	useEffect(() => {
		if (module) return;
		let current = true;
		loadMarkdown().then(
			(loaded) => current && setModule(loaded),
			// Opening the article again retries.
			() => current && setFailed(true),
		);
		return () => {
			current = false;
		};
	}, [module]);

	// The heavy part, once per text.
	const html = useMemo(
		() =>
			module?.renderMarkdown(markdown, url, markdownLabels(), { players }) ??
			null,
		[module, markdown, url, players],
	);

	useLayoutEffect(() => {
		if (html !== null && body.current) onRender?.(body.current);
	}, [html, onRender]);

	// Before the browser runs anything else, so that no image fails unseen.
	useLayoutEffect(() => {
		const element = body.current;
		if (!element) return;
		const onClick = (event: MouseEvent) => {
			const target = event.target instanceof Element ? event.target : null;
			const opener = target?.closest<HTMLElement>("button[data-image]");
			const img = opener?.querySelector("img");
			if (opener && img) {
				// Safari and Firefox don't focus a clicked button, and the
				// viewer returns focus to the image when it closes.
				opener.focus({ preventScroll: true });
				setImage({ src: img.currentSrc || img.src, alt: img.alt });
				setImageOpen(true);
				return;
			}
			const player = target?.closest<HTMLElement>("button[data-player]");
			if (player?.dataset.player) {
				const frame = platformFrame(player);
				// The player opens at the top of its card, the row under it.
				const card = player.closest("[data-media-card]");
				if (card) card.prepend(frame);
				else player.before(frame);
				player.remove();
				// The button pressed is gone: the focus goes to the player.
				frame.focus();
				return;
			}
			const audio = target?.closest<HTMLElement>("button[data-play]");
			if (audio?.dataset.play && audio.dataset.file) {
				play({
					kind: "episode",
					url: audio.dataset.play,
					published: audio.dataset.file,
					title,
					href: `/item/${itemId}`,
				});
				return;
			}
			// A transcript's Show more: its other paragraphs, the focus on the
			// first of them, as the button goes.
			const more = target?.closest("button[data-transcript-more]");
			if (more) {
				const rest = more.previousElementSibling;
				if (rest instanceof HTMLElement) {
					rest.hidden = false;
					const link = rest.querySelector("a");
					if (link) link.focus();
					else {
						rest.tabIndex = -1;
						rest.focus();
					}
				}
				more.remove();
				return;
			}
			const button = target?.closest("button[data-copy]");
			const code = button?.parentElement?.querySelector("code");
			if (!button || !code) return;
			copyText(code.textContent ?? "").then((copied) => {
				if (!copied) return;
				button.textContent = t("reader.copied");
				clearTimeout(timers.get(button));
				timers.set(
					button,
					setTimeout(() => {
						button.textContent = t("reader.copy");
					}, COPIED_FOR),
				);
			});
		};
		// Load errors don't bubble.
		const onError = (event: Event) => {
			const img = event.target;
			if (!(img instanceof HTMLImageElement)) return;
			// An image without alt text that is a link's only content stays,
			// so that the link keeps something to click.
			if (!img.alt.trim() && img.closest("a")) return;
			// Its alt text is no part of the article's text, which highlights
			// are anchored to.
			const alt = document.createElement("span");
			alt.dataset.alt = "";
			alt.textContent = img.alt;
			(img.closest("button[data-image]") ?? img).replaceWith(alt);
		};
		element.addEventListener("click", onClick);
		element.addEventListener("error", onError, true);
		// A video of the text starting pauses the bar; play doesn't bubble.
		element.addEventListener("play", pausePlayer, true);
		return () => {
			element.removeEventListener("click", onClick);
			element.removeEventListener("error", onError, true);
			element.removeEventListener("play", pausePlayer, true);
		};
	}, [setImageOpen, itemId, title]);

	if (failed) {
		return (
			<div className={styles.body}>
				<Notice
					role="alert"
					icon={<AlertIcon />}
					action={
						isWebUrl(url) && (
							<LinkButton href={url} isExternal>
								{t("reader.openOriginal")}
							</LinkButton>
						)
					}
				>
					{t("reader.textFailed")}
				</Notice>
			</div>
		);
	}
	return (
		<>
			<div
				ref={body}
				className={styles.body}
				// Not before it's rendered: Listen would find nothing to read.
				data-listen={html === null ? undefined : listen}
				data-listen-title={listenTitle}
				lang={lang}
				dir={dir}
				// The renderer escapes raw HTML and keeps only safe link and image
				// targets (markdown.ts).
				// biome-ignore lint/security/noDangerouslySetInnerHtml: see above
				dangerouslySetInnerHTML={html === null ? undefined : { __html: html }}
			/>
			<ImageViewer
				image={image}
				isOpen={imageOpen}
				onOpenChange={setImageOpen}
			/>
		</>
	);
});

/** The icon of a text note's notice. */
function noteIcon(note: Note): ReactNode {
	switch (note) {
		case "pending":
			return <ClockIcon />;
		case "paywall":
			return <LockIcon />;
		case "challenge":
			return <AlertIcon />;
		case "region":
			return <GlobeIcon />;
		default:
			return <FileTextIcon />;
	}
}
