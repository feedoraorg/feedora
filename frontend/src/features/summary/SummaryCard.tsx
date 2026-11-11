import { useId, useRef } from "react";
import type { ArticleSummary } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button, PlainButton } from "../../ui/Button";
import { IconButton } from "../../ui/IconButton";
import { ChevronDownIcon, RefreshIcon } from "../../ui/icons/icons";
import { Link } from "../../ui/Link";
import { useStoredChoice } from "../list/filter";
import styles from "./Summary.module.css";
import { splitSummary } from "./summary";
import type { SummaryRun } from "./useSummarize";

const FOLDED_KEY = "feedora.summary.collapsed";

function storedFolded(): boolean {
	try {
		return localStorage.getItem(FOLDED_KEY) !== null;
	} catch {
		return false;
	}
}

/** Whether summary cards are folded, remembered on this device. */
export function useSummaryFolded() {
	return useStoredChoice(FOLDED_KEY, "1", storedFolded);
}

/** The article's summary between its header and its text: the TL;DR and
    key points, foldable. Once Summarize is pressed it keeps the room a
    summary takes, so the text below doesn't move as it streams in. */
export function SummaryCard({
	summary,
	run,
	lang,
	isFolded,
	onFold,
	isReserved,
	onRegenerate,
}: {
	summary: ArticleSummary | null;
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
	const failure = run?.status === "failed" ? run.error : null;
	const written = isStreaming
		? { ...splitSummary(run.text, { isPartial: true }), lang }
		: summary;
	return (
		<section
			className={styles.card}
			aria-labelledby={heading}
			aria-busy={isStreaming || undefined}
		>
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
				{summary && (
					<IconButton
						label={t("summary.regenerate")}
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
								? t("summary.notConfigured")
								: failure.message}
							<SetupLinks code={failure.code} />
						</p>
						<Button
							onPress={() => {
								// Retry goes away as the summary is written again.
								toggle.current?.focus();
								onRegenerate();
							}}
						>
							{t("summary.retry")}
						</Button>
					</div>
				)}
				{!isFolded && written && (
					<>
						<Written {...written} />
						{!run && summary?.shortened && (
							<p className={styles.note}>{t("summary.shortened")}</p>
						)}
					</>
				)}
			</div>
		</section>
	);
}

/** Where to set up what the summary lacks. */
function SetupLinks({ code }: { code: string }) {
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
