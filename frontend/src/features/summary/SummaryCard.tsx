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
import { t } from "../../lib/i18n";
import { Button, PlainButton } from "../../ui/Button";
import { IconButton } from "../../ui/IconButton";
import { ChevronDownIcon, RefreshIcon } from "../../ui/icons/icons";
import { Link } from "../../ui/Link";
import { useStoredChoice } from "../list/filter";
import styles from "./Summary.module.css";
import {
	discussionBlocks,
	languageName,
	sizeLabel,
	splitSummary,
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
	article,
	discussion,
	onSummarizeDiscussion,
	lang,
	isFolded,
	onFold,
}: {
	/** The card's section, to scroll to it. */
	ref?: Ref<HTMLElement>;
	article: SummaryPart<ArticleSummary>;
	/** Null without a discussion thread or a stored discussion summary. */
	discussion: SummaryPart<DiscussionSummary> | null;
	onSummarizeDiscussion: (() => void) | undefined;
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
					<Regenerate kind="article" onPress={article.onRegenerate} />
				)}
			</div>
			<Part
				kind="article"
				part={article}
				hasHeading={discussion !== null}
				lang={lang}
				isFolded={isFolded}
				focusHeader={focusHeader}
			/>
			{discussion && hasDiscussion && (
				<Part
					kind="discussion"
					part={discussion}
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

function Regenerate({
	kind,
	onPress,
}: {
	kind: SummaryKind;
	onPress: () => void;
}) {
	return (
		<IconButton
			label={t(
				kind === "article" ? "summary.regenerate" : "discussion.regenerate",
			)}
			icon={<RefreshIcon />}
			onPress={onPress}
		/>
	);
}

/** One summary in the card, under its own heading when the card holds the
    discussion's too. A failure shows even folded: it is never silent. */
function Part({
	kind,
	part,
	hasHeading,
	lang,
	isFolded,
	focusHeader,
}: {
	kind: SummaryKind;
	part: SummaryPart<ArticleSummary> | SummaryPart<DiscussionSummary>;
	hasHeading: boolean;
	lang: string | undefined;
	isFolded: boolean;
	focusHeader: () => void;
}) {
	const heading = useId();
	const { summary, run, asking } = part;
	const { locale } = useLocale();
	if (!summary && !run && !asking) return null;
	const regenerateHere = () => {
		focusHeader();
		part.onRegenerate();
	};
	const isStreaming = run?.status === "streaming";
	const failure = run?.status === "failed" ? run.error : null;
	const streamed = isStreaming ? run.text : null;
	let written: ReactNode = null;
	if (kind === "article") {
		const stored = summary as ArticleSummary | null;
		const shown =
			streamed === null
				? stored
				: { ...splitSummary(streamed, { isPartial: true }), lang };
		written = shown && <Written {...shown} />;
	} else {
		const stored = summary as DiscussionSummary | null;
		const shown =
			streamed === null ? stored : { text: streamed, lang, isPartial: true };
		written = shown && <DiscussionText {...shown} />;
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
					{summary && <Regenerate kind={kind} onPress={part.onRegenerate} />}
				</div>
			)}
			<div
				className={styles.content}
				// A question takes only its own room.
				data-reserved={
					(part.isReserved && !isFolded && !(asking && !run)) || undefined
				}
			>
				{failure && (
					<div className={styles.failure}>
						<p role="alert" className={styles.error}>
							{failure.code === "ai_not_configured"
								? t(
										kind === "article"
											? "summary.notConfigured"
											: "discussion.notConfigured",
									)
								: failure.message}
							<SetupLinks code={failure.code} />
						</p>
						<Button onPress={regenerateHere}>{t("summary.retry")}</Button>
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
			{isFetching
				? t("discussion.fetching")
				: t(kind === "article" ? "summary.writing" : "discussion.writing")}
			{isSlow && !hasText && ` ${t("summary.slow")}`}
		</>
	);
}

/** What the stored summary may be out of: shortened for the model (the
    article, or the discussion's comments), in another language than
    the output language, or of an older text. Nothing is regenerated without
    asking (product §6). */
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
		code === "ai_not_configured"
			? (["providers", "models"] as const)
			: code === "provider_needs_key" || code === "ai_bad_key"
				? (["providers"] as const)
				: [
							"ai_unknown_model",
							"ai_limit_too_small",
							"ai_too_long",
							"ai_refused",
						].includes(code)
					? (["models"] as const)
					: [];
	return links.map((section) => (
		<span key={section}>
			{" · "}
			<Link href={`/settings#${section}`} className={styles.link}>
				{t(`settings.${section}`)}
			</Link>
		</span>
	));
}

function Written({
	tldr,
	points,
	lang,
}: {
	tldr: string;
	points: readonly string[];
	lang: string | undefined;
}) {
	return (
		<div lang={lang} dir="auto">
			<p className={styles.tldr}>{tldr}</p>
			{points.length > 0 && (
				<ul className={styles.points}>
					{points.map((point, index) => (
						// The points only grow at the end while streaming.
						// biome-ignore lint/suspicious/noArrayIndexKey: see above
						<li key={index}>{point}</li>
					))}
				</ul>
			)}
		</div>
	);
}

/** The discussion's viewpoints, then the line that names the corrections
    and their list. */
function DiscussionText({
	text,
	lang,
	isPartial,
}: {
	text: string;
	lang: string | undefined;
	isPartial?: boolean;
}) {
	return (
		<div className={styles.discussion} lang={lang} dir="auto">
			{discussionBlocks(text, { isPartial }).map((block, index) =>
				"line" in block ? (
					// The blocks only grow at the end while streaming.
					// biome-ignore lint/suspicious/noArrayIndexKey: see above
					<p key={index} className={styles.tldr}>
						{block.line}
					</p>
				) : (
					// biome-ignore lint/suspicious/noArrayIndexKey: see above
					<ul key={index} className={styles.points}>
						{block.points.map((point, at) => (
							// biome-ignore lint/suspicious/noArrayIndexKey: see above
							<li key={at}>{point}</li>
						))}
					</ul>
				),
			)}
		</div>
	);
}
