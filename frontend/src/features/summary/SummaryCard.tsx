import {
	type ReactNode,
	type Ref,
	useEffect,
	useId,
	useRef,
	useState,
} from "react";
import { useLocale } from "react-aria-components";
import type { ArticleSummary, DiscussionSummary } from "../../lib/apiTypes";
import { sentences, t } from "../../lib/i18n";
import { Button, PlainButton } from "../../ui/Button";
import { IconButton } from "../../ui/IconButton";
import {
	ChevronDownIcon,
	HeadphonesIcon,
	RefreshIcon,
} from "../../ui/icons/icons";
import { Link } from "../../ui/Link";
import { useStoredChoice } from "../list/filter";
import { type ListenTarget, listenTo } from "../listen/start";
import { closePlayer, usePlaying } from "../player/player";
import { RenderedMarkdown } from "../reader/RenderedMarkdown";
import { useSettings } from "../settings/useSettings";
import styles from "./Summary.module.css";
import {
	detailLabel,
	languageName,
	separatedBlocks,
	sizeLabel,
	streamedMarkdown,
	summaryMarkdown,
} from "./summary";
import type { SummaryKind, SummaryRun, SummarySize } from "./useSummarize";

const FOLDED_KEY = "feedora.summary.collapsed";

/** Whether summary cards are folded, remembered on this device. */
export function useSummaryFolded() {
	return useStoredChoice(FOLDED_KEY, "1", () => {
		try {
			return localStorage.getItem(FOLDED_KEY) !== null;
		} catch {
			return false;
		}
	});
}

/** One summary of the card: stored, being written, or neither. */
export type SummaryPart<S> = {
	summary: S | null;
	run: SummaryRun | null;
	/** Once Summarize was pressed here: it keeps the room a summary takes. */
	isReserved: boolean;
	/** Regenerate, or Retry: it does nothing while a summary is written. */
	onRegenerate: () => void;
	/** A call big enough to ask first, until it is run or dropped. */
	asking?: SummarySize | null;
	onConfirm?: () => void;
	onCancel?: () => void;
};

/** The article's summaries between its header and its text, foldable as
    one: the article's TL;DR and key points, then, on an article with a
    discussion, the discussion's viewpoints and corrections, or Summarize
    discussion until they exist (product §5). Each keeps the room a summary
    takes once pressed, so the text below doesn't move as it streams in. */
export function SummaryCard({
	ref,
	url,
	article,
	discussion,
	site,
	onSummarizeDiscussion,
	listen,
	lang,
	isFolded,
	onFold,
}: {
	/** The card's section, to scroll to it. */
	ref?: Ref<HTMLElement>;
	/** The article's address, which a summary's relative links resolve
	    against. */
	url: string;
	article: SummaryPart<ArticleSummary>;
	/** Null without a discussion thread or a stored discussion summary. */
	discussion: SummaryPart<DiscussionSummary> | null;
	/** The name of the discussion's site, such as Hacker News, if known. */
	site?: string;
	onSummarizeDiscussion: (() => void) | undefined;
	/** The article's, whose summaries Listen reads, each on its own; null
	    where the browser can't read aloud. */
	listen: ListenTarget | null;
	/** The output language a new summary is written in. */
	lang: string | undefined;
	isFolded: boolean;
	onFold: (isFolded: boolean) => void;
}) {
	const heading = useId();
	const toggle = useRef<HTMLButtonElement>(null);
	// Retry and the notes' Regenerate go away as the summary is written
	// again: the header keeps the focus.
	const focusHeader = () => toggle.current?.focus();
	const hasDiscussion =
		discussion !== null &&
		(discussion.summary || discussion.run || discussion.asking) != null;
	return (
		<section ref={ref} className={styles.card} aria-labelledby={heading}>
			<div className={styles.header}>
				<h3 id={heading} className={styles.heading}>
					<PlainButton
						ref={toggle}
						className={styles.toggle}
						aria-expanded={!isFolded}
						onPress={() => onFold(!isFolded)}
					>
						<ChevronDownIcon />
						{t("summary.title")}
					</PlainButton>
				</h3>
				{!discussion && article.summary && (
					<Actions
						kind="article"
						// Its text shows only unfolded.
						listen={isFolded ? null : listen}
						isWriting={article.run?.status === "streaming"}
						onRegenerate={article.onRegenerate}
					/>
				)}
			</div>
			<Part
				kind="article"
				url={url}
				part={article}
				listen={listen}
				hasHeading={discussion !== null}
				lang={lang}
				isFolded={isFolded}
				focusHeader={focusHeader}
			/>
			{discussion && hasDiscussion && (
				<Part
					kind="discussion"
					url={url}
					part={discussion}
					listen={listen}
					site={site}
					hasHeading
					lang={lang}
					isFolded={isFolded}
					focusHeader={focusHeader}
				/>
			)}
			{!isFolded && !hasDiscussion && onSummarizeDiscussion && (
				<p className={styles.more}>
					<Button onPress={onSummarizeDiscussion}>
						{t("reader.summarizeDiscussion")}
					</Button>
				</p>
			)}
		</section>
	);
}

/** A stored summary's Listen and Regenerate. While the summary is written
    again, Listen stays in place, disabled, so that Regenerate doesn't move
    when it ends. */
function Actions({
	kind,
	listen,
	isWriting,
	onRegenerate,
}: {
	kind: SummaryKind;
	listen: ListenTarget | null;
	isWriting: boolean;
	onRegenerate: () => void;
}) {
	const article = kind === "article";
	return (
		<span className={styles.actions}>
			{listen && (
				<IconButton
					label={t(article ? "summary.listen" : "discussion.listen")}
					icon={<HeadphonesIcon />}
					isDisabled={isWriting}
					onPress={() => listenTo({ ...listen, key: listenKey(listen, kind) })}
				/>
			)}
			<IconButton
				label={t(article ? "summary.regenerate" : "discussion.regenerate")}
				icon={<RefreshIcon />}
				onPress={onRegenerate}
			/>
		</span>
	);
}

/** The summary's own text for Listen, apart from the article's. */
function listenKey(listen: ListenTarget, kind: SummaryKind): string {
	return `${listen.key}-${kind}-summary`;
}

/** What a failed summary says: a discussion's site by its name, when known,
    rather than "its site". */
function failureMessage(
	kind: SummaryKind,
	failure: { code: string; message: string },
	site: string | undefined,
): string {
	if (failure.code === "ai_not_configured") {
		return t(
			kind === "article" ? "summary.notConfigured" : "discussion.notConfigured",
		);
	}
	if (site && failure.code === "discussion_removed") {
		return t("discussion.removed", { site });
	}
	if (site && failure.code === "discussion_unreachable") {
		return t("discussion.unreachable", { site });
	}
	return failure.message;
}

/** One summary in the card, under its own heading when the card holds the
    discussion's too. A failure shows even folded: it is never silent. */
function Part({
	kind,
	url,
	part,
	listen,
	site,
	hasHeading,
	lang,
	isFolded,
	focusHeader,
}: {
	kind: SummaryKind;
	url: string;
	part: SummaryPart<ArticleSummary> | SummaryPart<DiscussionSummary>;
	listen: ListenTarget | null;
	site?: string;
	hasHeading: boolean;
	lang: string | undefined;
	isFolded: boolean;
	focusHeader: () => void;
}) {
	const heading = useId();
	const { summary, run, asking } = part;
	const { locale } = useLocale();
	const isStreaming = run?.status === "streaming";
	const key = listen ? listenKey(listen, kind) : undefined;
	// Written again, the summary Listen reads is gone.
	const playing = usePlaying();
	useEffect(() => {
		if (isStreaming && playing?.kind === "listen" && playing.key === key)
			closePlayer();
	}, [isStreaming, playing, key]);
	if (!summary && !run && !asking) return null;
	const regenerateHere = () => {
		focusHeader();
		part.onRegenerate();
	};
	const failure = run?.status === "failed" ? run.error : null;
	const streamed = isStreaming ? run.text : null;
	// As the model wrote it: streamed, or stored, whose language it keeps.
	let written: ReactNode = null;
	if (streamed !== null) {
		written = (
			<Written
				markdown={streamedMarkdown(streamed)}
				url={url}
				lang={lang}
				listen={key}
			/>
		);
	} else if (summary) {
		const markdown =
			"text" in summary ? summary.text : summaryMarkdown(summary);
		written = (
			<Written markdown={markdown} url={url} lang={summary.lang} listen={key} />
		);
	}
	return (
		<section
			className={styles.part}
			aria-labelledby={hasHeading && !isFolded ? heading : undefined}
		>
			{hasHeading && !isFolded && (
				<div className={styles.header}>
					<h4 id={heading} className={styles.partHeading}>
						{t(kind === "article" ? "summary.article" : "summary.discussion")}
					</h4>
					{summary && (
						<Actions
							kind={kind}
							listen={listen}
							isWriting={isStreaming}
							onRegenerate={part.onRegenerate}
						/>
					)}
				</div>
			)}
			<div
				className={styles.content}
				// The room a full summary takes, while it streams in: a question
				// takes only its own, and a short summary, once written, too.
				data-reserved={
					(part.isReserved && !isFolded && isStreaming) || undefined
				}
			>
				{failure && (
					<div className={styles.failure}>
						<p role="alert" className={styles.error}>
							{failureMessage(kind, failure, site)}
							<SetupLinks code={failure.code} />
						</p>
						{failure.code !== "discussion_removed" && (
							<Button onPress={regenerateHere}>{t("summary.retry")}</Button>
						)}
					</div>
				)}
				{asking && !run && (
					<div className={styles.asking}>
						<p className={styles.error}>
							{t(kind === "article" ? "summary.big" : "discussion.big", {
								size: sizeLabel(asking, locale),
							})}
						</p>
						<div className={styles.choices}>
							<Button variant="primary" onPress={part.onConfirm}>
								{t(
									kind === "article"
										? "reader.summarize"
										: "reader.summarizeDiscussion",
								)}
							</Button>
							<Button onPress={part.onCancel}>{t("summary.notNow")}</Button>
						</div>
					</div>
				)}
				{/* Always there, so that what it says is announced. */}
				<p role="status" className={styles.progress}>
					{isStreaming && (isFolded || run.text.trim() === "") && (
						<Progress
							kind={kind}
							hasText={run.text.trim() !== ""}
							step={run.step}
						/>
					)}
				</p>
				{!isFolded && written && (
					<>
						<div aria-busy={isStreaming || undefined}>{written}</div>
						{!run && summary && (
							<Notes
								kind={kind}
								summary={summary}
								lang={lang}
								onRegenerate={regenerateHere}
							/>
						)}
					</>
				)}
			</div>
		</section>
	);
}

// How long a model may take to start writing before the card says it's slow.
const SLOW_MS = 20_000;

/** While a summary is written and none of it shows yet: a line that says so,
    from the press on, with a pulse, and that the model is slow when no text
    came after a while. A discussion's says first that its comments are
    being fetched. Shown folded too, as a failure is. Unfolded, the text
    takes its place in the room kept for the summary, so nothing moves. */
function Progress({
	kind,
	hasText,
	step,
}: {
	kind: SummaryKind;
	hasText: boolean;
	step: string | undefined;
}) {
	const isFetching = step === "fetching";
	const [isSlow, setSlow] = useState(false);
	useEffect(() => {
		setSlow(false);
		// Only the model is slow: a slow site is asked again by the server.
		if (hasText || isFetching) return;
		const timer = setTimeout(() => setSlow(true), SLOW_MS);
		return () => clearTimeout(timer);
	}, [hasText, isFetching]);
	return (
		<>
			<span className={styles.pulse} aria-hidden="true" />
			{sentences(
				isFetching
					? t("discussion.fetching")
					: t(kind === "article" ? "summary.writing" : "discussion.writing"),
				isSlow && !hasText && t("summary.slow"),
			)}
		</>
	);
}

/** What the stored summary may be out of: shortened for the model (the
    article, or the discussion's comments), at another detail level than
    Summary detail's, in another language than the output language, or of an
    older text. Nothing is regenerated without asking (product §6). */
function Notes({
	kind,
	summary,
	lang,
	onRegenerate,
}: {
	kind: SummaryKind;
	summary: ArticleSummary | DiscussionSummary;
	lang: string | undefined;
	onRegenerate: () => void;
}) {
	const [isModelShown] = useModelShown();
	// The level Regenerate writes at.
	const detail = useSettings().data?.summary_detail;
	const { locale } = useLocale();
	const regenerate = (label: string) => (
		<PlainButton className={styles.action} onPress={onRegenerate}>
			{label}
		</PlainButton>
	);
	return (
		<>
			{summary.shortened && (
				<p className={styles.note}>
					{t(kind === "article" ? "summary.shortened" : "discussion.shortened")}
				</p>
			)}
			{"text_changed" in summary && summary.text_changed && (
				<p className={styles.note}>
					{t("summary.textChanged")}
					{" · "}
					{regenerate(t("summary.regenerateShort"))}
				</p>
			)}
			{summary.other_detail && detail && (
				<p className={styles.note}>
					{regenerate(
						t("summary.regenerateAs", { level: detailLabel(detail) }),
					)}
				</p>
			)}
			{summary.other_language && lang && (
				<p className={styles.note}>
					{regenerate(
						t("summary.regenerateIn", {
							language: languageName(lang, document.documentElement.lang),
						}),
					)}
				</p>
			)}
			{summary.tokens != null && (
				<p className={styles.note}>
					{t("summary.used", {
						size: sizeLabel(
							{ tokens: summary.tokens, cost: summary.cost ?? null },
							locale,
						),
					})}
				</p>
			)}
			{isModelShown && summary.model && (
				<ModelNote model={summary.model} className={styles.note} />
			)}
		</>
	);
}

const MODEL_SHOWN_KEY = "feedora.model.shown";

/** Whether summaries and chat answers name their model, chosen on this device
    in Settings > AI models: off by default, as it matters mostly while
    choosing a model. */
export function useModelShown() {
	return useStoredChoice(MODEL_SHOWN_KEY, "1", () => {
		try {
			return localStorage.getItem(MODEL_SHOWN_KEY) !== null;
		} catch {
			return false;
		}
	});
}

/** The model that wrote a summary or an answer, and the way to another one:
    a link, so Back returns to the article. */
export function ModelNote({
	model,
	className,
}: {
	model: string;
	className: string | undefined;
}) {
	return (
		<p className={className}>
			<span dir="auto">{model}</span>
			{" · "}
			<Link href="/settings#models" className={styles.link}>
				{t("summary.changeModel")}
			</Link>
		</p>
	);
}

/** Where to set up what the summary lacks. */
export function SetupLinks({ code }: { code: string }) {
	const links =
		code === "ai_not_configured" || code === "speech_not_configured"
			? (["providers", "models"] as const)
			: code === "provider_needs_key" || code === "ai_bad_key"
				? (["providers"] as const)
				: [
							"ai_unknown_model",
							"ai_limit_too_small",
							"ai_too_long",
							"ai_refused",
							"speech_no_voice",
						].includes(code)
					? (["models"] as const)
					: code === "discussion_needs_sign_in"
						? (["browser"] as const)
						: [];
	return links.map((anchor) => (
		<span key={anchor}>
			{" · "}
			<Link href={`/settings#${anchor}`} className={styles.link}>
				{t(LINK_NAMES[anchor])}
			</Link>
		</span>
	));
}

/** The name of each group SetupLinks opens. */
const LINK_NAMES = {
	providers: "settings.providers",
	models: "settings.models",
	browser: "browser.title",
} as const;

/** A summary's Markdown, rendered as chat answers are: a TL;DR and its
    points, or a discussion's viewpoints and corrections. */
function Written({
	markdown,
	url,
	lang,
	listen,
}: {
	markdown: string;
	url: string;
	lang: string | undefined;
	listen: string | undefined;
}) {
	return (
		<RenderedMarkdown
			listen={listen}
			className={styles.written}
			markdown={separatedBlocks(markdown)}
			url={url}
			lang={lang}
		/>
	);
}
