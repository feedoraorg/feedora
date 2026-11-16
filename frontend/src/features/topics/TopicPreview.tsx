import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";
import { useLocale } from "react-aria-components";
import { ApiError, api } from "../../lib/api";
import type { Draft, PreviewRow } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { timeAgo } from "../../lib/time";
import { PlainButton } from "../../ui/Button";
import { CheckIcon, XIcon } from "../../ui/icons/icons";
import { useStatus } from "../status/useStatus";
import styles from "./Topics.module.css";

export const PREVIEW_KEY = ["topic-preview"] as const;

// The pause in typing after which the preview follows the draft.
const TYPING_PAUSE = 600;

/** ✓ belongs or ✗ doesn't, by article; an article left out is neutral. */
export type Marks = ReadonlyMap<number, boolean>;

/** The next mark of a preview row: neutral → ✓ → ✗ → neutral. */
export function nextMark(mark: boolean | undefined): boolean | undefined {
	return mark === undefined ? true : mark ? false : undefined;
}

/** `value`, once it has stayed the same for `delay` ms. */
function useSettled<T>(value: T, delay: number): T {
	const [settled, setSettled] = useState(value);
	useEffect(() => {
		const timer = setTimeout(() => setSettled(value), delay);
		return () => clearTimeout(timer);
	}, [value, delay]);
	return settled;
}

/** The ~20 recent articles that best match the draft, refreshed after typing
    pauses; pressing one cycles its mark, which saving sends as examples. */
export function TopicPreview({
	draft,
	marks,
	onMark,
	onShown,
}: {
	draft: Draft;
	marks: Marks;
	onMark: (id: number, mark: boolean | undefined) => void;
	/** Runs with the ids of the rows shown, each time they change. */
	onShown: (ids: number[]) => void;
}) {
	const heading = useId();
	// As one string, so that each render's equal draft counts as unchanged.
	const settled = useSettled(
		JSON.stringify([draft.name, draft.description, draft.keywords]),
		TYPING_PAUSE,
	);
	const [name = "", description = "", keywords = ""]: string[] =
		JSON.parse(settled);
	const preview = useQuery({
		queryKey: [...PREVIEW_KEY, name, description, keywords],
		queryFn: ({ signal }) =>
			api("post", "/api/topics/preview", {
				body: { name, description, keywords },
				signal,
			}),
		enabled: name.trim() !== "",
		// The rows stay while the next ones load, so they don't jump.
		placeholderData: keepPreviousData,
		staleTime: Number.POSITIVE_INFINITY,
		retry: false,
	});
	const code =
		preview.error instanceof ApiError ? preview.error.code : undefined;
	const rows = name.trim() ? preview.data : undefined;
	const shown = preview.isError ? undefined : rows;
	// Not on every render: only once the rows shown change.
	const shownIds = JSON.stringify(shown?.map((row) => row.id) ?? []);
	const report = useRef(onShown);
	report.current = onShown;
	useEffect(() => report.current(JSON.parse(shownIds)), [shownIds]);

	return (
		<section className={styles.preview} aria-labelledby={heading}>
			<h3 id={heading} className={styles.previewTitle}>
				{t("topic.preview")}
			</h3>
			<p className={styles.help} aria-live="polite">
				{!name.trim()
					? t("topic.previewName")
					: code === "model_not_ready"
						? t("topic.previewNotReady")
						: preview.isError
							? t("topic.previewFailed")
							: !rows
								? t("savedSearch.loading")
								: rows.length === 0
									? t("topic.previewNone")
									: t("topic.previewHelp")}
			</p>
			{shown && shown.length > 0 && (
				<ul className={styles.rows}>
					{shown.map((row) => (
						<Row
							key={row.id}
							row={row}
							mark={marks.get(row.id)}
							onMark={onMark}
						/>
					))}
				</ul>
			)}
		</section>
	);
}

function Row({
	row,
	mark,
	onMark,
}: {
	row: PreviewRow;
	mark: boolean | undefined;
	onMark: (id: number, mark: boolean | undefined) => void;
}) {
	const { locale } = useLocale();
	const timeZone = useStatus().data?.time_zone ?? "UTC";
	const source = row.sources[0]?.title;
	return (
		<li>
			<PlainButton
				className={styles.row}
				data-mark={mark === undefined ? undefined : mark ? "in" : "out"}
				onPress={() => onMark(row.id, nextMark(mark))}
			>
				<span className={styles.mark}>
					{mark !== undefined && (
						<span
							role="img"
							aria-label={t(mark ? "topic.belongs" : "topic.notBelongs")}
						>
							{mark ? <CheckIcon /> : <XIcon />}
						</span>
					)}
				</span>
				<span className={styles.rowTitle} dir="auto">
					{row.title}
				</span>
				<span className={styles.meta}>
					{source && <span dir="auto">{source}</span>}
					<time dateTime={row.first_seen_at}>
						{timeAgo(row.first_seen_at, Date.now(), timeZone, locale)}
					</time>
				</span>
			</PlainButton>
		</li>
	);
}
