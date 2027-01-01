// SPDX-License-Identifier: AGPL-3.0-only

import {
	type ReactNode,
	type RefObject,
	Suspense,
	useCallback,
	useEffect,
	useLayoutEffect,
	useRef,
	useState,
} from "react";
import { useLocale } from "react-aria-components";
import type { FocusMode } from "../../app/focusMode";
import { type ListRoute, routeUrl, useBackClosable } from "../../app/router";
import type { Item } from "../../lib/apiTypes";
import { useCjkFont } from "../../lib/cjkFonts";
import { IS_DEMO } from "../../lib/demo";
import { HELD } from "../../lib/heldQuery";
import { listOf, t } from "../../lib/i18n";
import { PHONE, useMediaQuery } from "../../lib/media";
import { useShortcut } from "../../lib/shortcuts";
import { formatDate, readingMinutes } from "../../lib/time";
import { LinkButton } from "../../ui/Button";
import { Notice } from "../../ui/Card";
import {
	AlertIcon,
	ClockIcon,
	FileTextIcon,
	GlobeIcon,
	LockIcon,
} from "../../ui/icons/icons";
import { Link } from "../../ui/Link";
import { canListen, listenTo } from "../listen/start";
import { useSettings } from "../settings/useSettings";
import { SourceIcon } from "../sources/SourceIcon";
import { sourceName, withSender } from "../sources/sources";
import { useSources } from "../sources/useSources";
import { outputTag } from "../summary/summary";
import { useSummarize } from "../summary/useSummarize";
import { ArticleTopics } from "../topics/ArticleTopics";
import { TranslationLine } from "../translation/TranslationLine";
import { shownTranslation, writingDirection } from "../translation/translation";
import { useTranslate } from "../translation/useTranslate";
import { ArticleBody } from "./ArticleBody";
import { ArticlePlaceholder } from "./ArticlePlaceholder";
import {
	ArticleToolbar,
	PhoneBottomBar,
	PhoneTopBar,
	type TranslationMenu,
	useArticleShortcuts,
} from "./ArticleToolbar";
import {
	translationToggle,
	useAnnounceTranslation,
	useShownItem,
} from "./articleTranslation";
import { LinkCard, TextLabel } from "./HackerNewsText";
import { ChatDrawer, HighlightLayer, TranslateDialog } from "./lazyParts";
import { MediaFile } from "./MediaFile";
import styles from "./Reader.module.css";
import {
	dateOf,
	discussions,
	isWebUrl,
	type Note,
	siteOf,
	textNote,
} from "./reader";
import { useRevealCard } from "./revealCard";
import { StoryList } from "./StoryList";
import { SummaryTabs, useSummaryTab } from "./SummaryTabs";
import { forgetStep, stepOf } from "./step";
import { TranslatingText } from "./TranslatingText";
import { useItem, useMarkReadOnOpen, useReadingTime } from "./useItem";
import { WhyDialog } from "./WhyDialog";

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

type ArticleProps = {
	route: ListRoute;
	id: number;
	timeZone: string;
	pane: RefObject<HTMLElement | null>;
	announce: (text: string) => void;
	focus: FocusMode | null;
};

export function Article({
	route,
	id,
	timeZone,
	pane,
	announce,
	focus,
}: ArticleProps) {
	const { locale } = useLocale();
	// The toolbar is split in two.
	const isPhone = useMediaQuery(PHONE);
	const query = useItem(id, { untilExtracted: true });
	const translate = useTranslate(query.data, id);
	const [isPickingLanguage, setPickingLanguage] = useState(false);
	// The article as shown: its translation, or the one being written, in
	// place of its title, text and language (product §6, Translation).
	const item = useShownItem(query.data, translate);
	useMarkReadOnOpen(item, query.isFetching);
	useReadingTime(item);
	useArticleShortcuts(item);
	useAnnounceStep(id, item, query.isError, announce);
	useAnnounceTranslation(translate, query.data?.lang ?? null, announce);
	const summarize = useSummarize(query.data, id);
	const tab = useSummaryTab();
	const discussionSummary = useSummarize(query.data, id, "discussion");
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
	const settings = useSettings(HELD).data;
	const outputLang = outputTag(settings);
	// Another article starts at the top.
	useLayoutEffect(() => {
		if (pane.current) pane.current.scrollTop = 0;
	}, [pane]);
	const cjk = useCjkFont(
		item ? `${item.title}\n${item.text ?? ""}` : "",
		item?.lang,
	);
	const sources = useSources(HELD).data;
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

	// The focus the placeholder had, on Back or Try again, goes to the title.
	const waitedFocus = useRef(false);
	const isLoaded = item !== undefined;
	useEffect(() => {
		if (!isLoaded || !waitedFocus.current) return;
		waitedFocus.current = false;
		if (document.activeElement === document.body)
			title.current?.focus({ preventScroll: true });
	}, [isLoaded]);

	if (!item) {
		return (
			<ArticlePlaceholder
				query={query}
				route={route}
				focus={focus}
				onFocus={() => {
					waitedFocus.current = true;
				}}
			/>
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
	const post = item.hacker_news;
	// Who posted a link alone; a post's label names its author.
	const sharedBy =
		post?.text === "post" || post?.text === "both" ? null : post?.author;
	const linkCard = (
		<LinkCard
			item={item}
			onLoaded={() => {
				title.current?.focus({ preventScroll: true });
				announce(t("reader.hackerNews.article", { site: siteOf(item.url) }));
			}}
		/>
	);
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
					onSummarize={onSummarize}
					onChat={onChat}
					onListen={onListen}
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
						<time dateTime={dateOf(item)}>
							{formatDate(dateOf(item), timeZone, locale)}
						</time>
						{item.expected_seconds > 0 && (
							<span>
								{t("reader.minutes", {
									count: readingMinutes(item.expected_seconds),
								})}
							</span>
						)}
						{sharedBy && (
							<span dir="auto">
								{t("reader.hackerNews.sharedBy", { author: sharedBy })}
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
					{!item.text && linkCard}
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
				<TextLabel item={item} />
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
							media={item.media}
							lang={lang}
							dir={dir}
							listen={listen?.key}
							listenTitle={listen ? `${listen.key}-title` : undefined}
							onRender={onRender}
						/>
					)
				)}
				{item.text && linkCard}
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
