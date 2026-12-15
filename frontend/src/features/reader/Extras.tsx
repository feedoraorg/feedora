import { type ReactNode, type Ref, useRef } from "react";
import type { Item } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { PlainButton } from "../../ui/Button";
import { type Chip, ChipBar } from "../../ui/ChipBar";
import { SparklesIcon } from "../../ui/icons/icons";
import { useStoredValue } from "../list/filter";
import type { ListenTarget } from "../listen/start";
import { SummaryPanel } from "../summary/SummaryCard";
import type { useSummarize } from "../summary/useSummarize";
import styles from "./Reader.module.css";

type Extra = "summary" | "discussion" | "media" | "story";

const EXTRAS: readonly string[] = ["summary", "discussion", "media", "story"];

/** An extra shown as it is, without the AI panel's look: the article's
    media file, or the other articles of its story. */
type PlainExtra = { label: string; panel: ReactNode };

const EXTRAS_KEY = "feedora.extras";
// The summary card's fold, before the extras row: folded, nothing is open.
const FOLDED_KEY = "feedora.summary.collapsed";
const NONE = "none";

function storedExtra(): string {
	try {
		return (
			localStorage.getItem(EXTRAS_KEY) ??
			(localStorage.getItem(FOLDED_KEY) === null ? "summary" : NONE)
		);
	} catch {
		return "summary";
	}
}

/** The open extra, or none, remembered on this device: the Summary at
    first, as the summary card was open. */
export function useOpenExtra(): [Extra | null, (extra: Extra | null) => void] {
	const [stored, set] = useStoredValue(EXTRAS_KEY, storedExtra);
	const open =
		stored !== null && EXTRAS.includes(stored) ? (stored as Extra) : null;
	return [
		open,
		(extra) => {
			set(extra ?? NONE);
			try {
				localStorage.removeItem(FOLDED_KEY);
			} catch {}
		},
	];
}

type Summarize = ReturnType<typeof useSummarize>;

/** The extras row under the article's header (product §5): a chip for each
    extra the article has or can have made, the TL;DR's start while the
    Summary is closed, and the open extra's panel. AI-made extras carry a
    sparkle. */
export function Extras({
	item,
	summarize,
	discussionSummary,
	open,
	onOpen,
	onSummarize,
	onSummarizeDiscussion,
	panel,
	listen,
	lang,
	timeZone,
	media,
	story,
}: {
	item: Item;
	summarize: Summarize;
	discussionSummary: Summarize;
	open: Extra | null;
	onOpen: (extra: Extra | null) => void;
	/** Opens the Summary and writes it; undefined without text. */
	onSummarize: (() => void) | undefined;
	onSummarizeDiscussion: (() => void) | undefined;
	/** The open panel, which Summarize scrolls to. */
	panel: Ref<HTMLElement>;
	listen: ListenTarget | null;
	lang: string | undefined;
	timeZone: string;
	media?: PlainExtra;
	story?: PlainExtra;
}) {
	const row = useRef<HTMLDivElement>(null);
	const focusChips = () =>
		row.current
			?.querySelector<HTMLElement>('[aria-pressed="true"], button')
			?.focus();
	const hasSummary = !!(item.summary || summarize.run || summarize.asking);
	const hasDiscussion = !!(item.has_discussion || item.discussion_summary);
	// A discussion not summarized yet has nothing to open: its chip starts
	// the summary, as Summarize does.
	const hasDiscussionSummary = !!(
		item.discussion_summary ||
		discussionSummary.run ||
		discussionSummary.asking
	);
	const chips: Chip<Extra>[] = [];
	if (hasSummary || onSummarize) {
		chips.push({
			id: "summary",
			label: t(hasSummary ? "summary.title" : "reader.summarize"),
			icon: <SparklesIcon />,
		});
	}
	const site =
		item.sources.find((source) => source.comments_site)?.comments_site ??
		undefined;
	if (hasDiscussion) {
		chips.push({
			id: "discussion",
			label: site ?? t("extras.discussion"),
			icon: <SparklesIcon />,
		});
	}
	if (media) chips.push({ id: "media", label: media.label });
	if (story) chips.push({ id: "story", label: story.label });
	if (chips.length === 0) return null;
	// An extra opens only once it has something to show.
	const shown =
		(open === "summary" && hasSummary) ||
		(open === "discussion" && hasDiscussionSummary) ||
		(open === "media" && media) ||
		(open === "story" && story)
			? open
			: null;
	return (
		<div className={styles.extras}>
			<div ref={row}>
				<ChipBar
					label={t("extras.label")}
					chips={chips}
					selected={shown}
					onChange={(extra) =>
						extra === "summary" && !hasSummary
							? onSummarize?.()
							: extra === "discussion" && !hasDiscussionSummary
								? onSummarizeDiscussion?.()
								: onOpen(extra)
					}
				/>
			</div>
			{shown !== "summary" && item.summary && !summarize.run && (
				<PlainButton className={styles.tldr} onPress={() => onOpen("summary")}>
					<span lang={item.summary.lang}>{item.summary.tldr}</span>
				</PlainButton>
			)}
			{hasSummary && (
				<SummaryPanel
					ref={shown === "summary" ? panel : undefined}
					kind="article"
					url={item.url}
					part={{
						summary: item.summary,
						run: summarize.run,
						isReserved: summarize.hasStarted,
						onRegenerate: summarize.start,
						asking: summarize.asking,
						onConfirm: summarize.confirm,
						onCancel: summarize.cancel,
					}}
					listen={listen}
					lang={lang}
					timeZone={timeZone}
					isOpen={shown === "summary"}
					focusChips={focusChips}
				/>
			)}
			{hasDiscussionSummary && (
				<SummaryPanel
					ref={shown === "discussion" ? panel : undefined}
					kind="discussion"
					url={item.url}
					part={{
						summary: item.discussion_summary,
						run: discussionSummary.run,
						isReserved: discussionSummary.hasStarted,
						onRegenerate: discussionSummary.start,
						asking: discussionSummary.asking,
						onConfirm: discussionSummary.confirm,
						onCancel: discussionSummary.cancel,
					}}
					site={site}
					listen={listen}
					lang={lang}
					timeZone={timeZone}
					isOpen={shown === "discussion"}
					focusChips={focusChips}
				/>
			)}
			{shown === "media" && media?.panel}
			{shown === "story" && story?.panel}
		</div>
	);
}
