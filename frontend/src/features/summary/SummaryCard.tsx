import { type ReactNode, useEffect, useId, useRef, useState } from "react";
import type { ArticleSummary, DiscussionSummary } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button, PlainButton } from "../../ui/Button";
import { IconButton } from "../../ui/IconButton";
import { ChevronDownIcon, RefreshIcon } from "../../ui/icons/icons";
import { Link } from "../../ui/Link";
import { useStoredChoice } from "../list/filter";
import styles from "./Summary.module.css";
import { discussionBlocks, languageName, splitSummary } from "./summary";
import type { SummaryKind, SummaryRun } from "./useSummarize";

const FOLDED_KEYS = {
	article: "feedora.summary.collapsed",
	discussion: "feedora.discussion.collapsed",
} as const;

/** Whether `kind`'s summary cards are folded, remembered on this device. */
export function useSummaryFolded(kind: SummaryKind) {
	const key = FOLDED_KEYS[kind];
	return useStoredChoice(key, "1", () => {
		try {
			return localStorage.getItem(key) !== null;
		} catch {
			return false;
		}
	});
}

/** The stored summary of either kind. */
type Stored =
	| { kind: "article"; summary: ArticleSummary | null }
	| { kind: "discussion"; summary: DiscussionSummary | null };

/** The article's summary between its header and its text: the TL;DR and
    key points, foldable. Once Summarize is pressed it keeps the room a
    summary takes, so the text below doesn't move as it streams in. The
    discussion's summary follows it, as its viewpoints and corrections. */
export function SummaryCard({
	stored,
	run,
	lang,
	isFolded,
	onFold,
	isReserved,
	onRegenerate,
}: {
	stored: Stored;
	run: SummaryRun | null;
	/** The output language a new summary is written in. */
	lang: string | undefined;
	isFolded: boolean;
	onFold: (isFolded: boolean) => void;
	isReserved: boolean;
	/** Regenerate, or Retry: it does nothing while a summary is written. */
	onRegenerate: () => void;
}) {
	const heading = useId();
	const toggle = useRef<HTMLButtonElement>(null);
	const isStreaming = run?.status === "streaming";
	// Retry and the notes' Regenerate go away as the summary is written
	// again: the header keeps the focus.
	const regenerateHere = () => {
		toggle.current?.focus();
		onRegenerate();
	};
	const failure = run?.status === "failed" ? run.error : null;
	const { summary } = stored;
	const names =
		stored.kind === "article"
			? { title: t("summary.title"), regenerate: t("summary.regenerate") }
			: {
					title: t("discussion.title"),
					regenerate: t("discussion.regenerate"),
				};
	const streamed = isStreaming ? run.text : null;
	let written: ReactNode = null;
	if (stored.kind === "article") {
		const shown =
			streamed === null
				? stored.summary
				: { ...splitSummary(streamed, { isPartial: true }), lang };
		written = shown && <Written {...shown} />;
	} else {
		const shown =
			streamed === null
				? stored.summary
				: { text: streamed, lang, isPartial: true };
		written = shown && <DiscussionText {...shown} />;
	}
	return (
		<section className={styles.card} aria-labelledby={heading}>
			<div className={styles.header}>
				<h3 id={heading} className={styles.heading}>
					<PlainButton
						ref={toggle}
						className={styles.toggle}
						aria-expanded={!isFolded}
						onPress={() => onFold(!isFolded)}
					>
						<ChevronDownIcon />
						{names.title}
					</PlainButton>
				</h3>
				{summary && (
					<IconButton
						label={names.regenerate}
						icon={<RefreshIcon />}
						onPress={onRegenerate}
					/>
				)}
			</div>
			<div
				className={styles.content}
				data-reserved={(isReserved && !isFolded) || undefined}
			>
				{/* Shown even folded: a failure is never silent. */}
				{failure && (
					<div className={styles.failure}>
						<p role="alert" className={styles.error}>
							{failure.code === "ai_not_configured"
								? t(
										stored.kind === "article"
											? "summary.notConfigured"
											: "discussion.notConfigured",
									)
								: failure.message}
							<SetupLinks code={failure.code} />
						</p>
						<Button onPress={regenerateHere}>{t("summary.retry")}</Button>
					</div>
				)}
				{/* Always there, so that what it says is announced. */}
				<p role="status" className={styles.progress}>
					{isStreaming && (isFolded || run.text.trim() === "") && (
						<Progress kind={stored.kind} hasText={run.text.trim() !== ""} />
					)}
				</p>
				{!isFolded && written && (
					<>
						<div aria-busy={isStreaming || undefined}>{written}</div>
						{!run && summary && (
							<Notes
								kind={stored.kind}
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
    came after a while. Shown folded too, as a failure is. Unfolded, the text
    takes its place in the room kept for the summary, so nothing moves. */
function Progress({ kind, hasText }: { kind: SummaryKind; hasText: boolean }) {
	const [isSlow, setSlow] = useState(false);
	useEffect(() => {
		if (hasText) return;
		const timer = setTimeout(() => setSlow(true), SLOW_MS);
		return () => clearTimeout(timer);
	}, [hasText]);
	return (
		<>
			<span className={styles.pulse} aria-hidden="true" />
			{t(kind === "article" ? "summary.writing" : "discussion.writing")}
			{isSlow && !hasText && ` ${t("summary.slow")}`}
		</>
	);
}

/** What the stored summary may be out of: shortened for the model (the
    article, or the discussion's earliest comments), in another language than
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
		</>
	);
}

/** Where to set up what the summary lacks. */
export function SetupLinks({ code }: { code: string }) {
	const links =
		code === "ai_not_configured"
			? (["providers", "models"] as const)
			: code === "provider_needs_key" || code === "ai_bad_key"
				? (["providers"] as const)
				: code === "ai_unknown_model" || code === "ai_limit_too_small"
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
