// SPDX-License-Identifier: AGPL-3.0-only

import { useEffect, useId, useRef, useState } from "react";
import { useLocale } from "react-aria-components";
import { ApiError } from "../../lib/api";
import { t } from "../../lib/i18n";
import type { StreamRun } from "../../lib/useChatStream";
import { Button } from "../../ui/Button";
import { DialogActions } from "../../ui/Dialog";
import { Select } from "../../ui/Select";
import { formatUsd } from "../ai/usage";
import { useSources } from "../sources/useSources";
import { useStatus } from "../status/useStatus";
import { SetupLinks } from "../summary/SummaryCard";
import { sizeLabel } from "../summary/summary";
import type { SummarySize } from "../summary/useSummarize";
import { choiceKey, choiceOf, useChoices } from "./choices";
import { coverage } from "./coverage";
import styles from "./Digests.module.css";
import {
	type FormChoice,
	PICKED,
	STREAM,
	storeChoice,
	storedChoice,
	streamChoiceLabel,
	useEstimate,
} from "./digests";

type Write = (
	choice: FormChoice,
	confirmed: boolean,
	onConfirm: (size: SummarySize) => void,
) => void;

export function DigestForm({
	run,
	onWrite,
	onStop,
	onCancel,
	onPickArticles,
}: {
	run: StreamRun | null;
	onWrite: Write;
	onStop: () => void;
	onCancel: () => void;
	onPickArticles: () => void;
}) {
	const { locale } = useLocale();
	const { groups, isLoaded } = useChoices();
	const sources = useSources();
	const picks = useStatus().data?.picked;
	// While articles are picked, New digest opens on them (product §8).
	const [chosen, setChoice] = useState<FormChoice>(() =>
		picks ? PICKED : storedChoice(),
	);
	// A saved search, topic or source deleted since it was chosen falls back
	// to the Stream, and so does Picked once it is empty.
	const chosenKey = choiceKey(chosen);
	const choice =
		chosen.view === "picked"
			? picks === 0
				? STREAM
				: chosen
			: isLoaded(chosen.view) &&
					chosen.view !== "stream" &&
					chosen.view !== "today" &&
					!groups.some((g) => g.options.some((o) => o.id === chosenKey))
				? STREAM
				: chosen;
	const estimate = useEstimate(choice);
	const isStreaming = run?.status === "streaming";
	const [asking, setAsking] = useState<SummarySize | null>(null);
	// Back to Write digest once the button that had the focus is gone.
	const actions = useRef<HTMLDivElement>(null);
	const estimateId = useId();
	const bigId = useId();
	const [refocus, setRefocus] = useState(false);
	useEffect(() => {
		if (!refocus || isStreaming) return;
		setRefocus(false);
		actions.current
			?.querySelector<HTMLButtonElement>("button:last-child")
			?.focus();
	}, [refocus, isStreaming]);
	const change = (next: FormChoice) => {
		setChoice(next);
		storeChoice(next);
		setAsking(null);
	};
	const cancel = () => {
		setAsking(null);
		setRefocus(true);
	};
	const stop = () => {
		onStop();
		setRefocus(true);
	};
	const write = (confirmed: boolean) => {
		setAsking(null);
		onWrite(choice, confirmed, setAsking);
	};
	const found = estimate.data;
	const cost = found?.stories && !isStreaming ? found.cost : null;
	const estimateText =
		cost === null
			? null
			: t("digests.estimate", { cost: formatUsd(cost, locale) });
	return (
		<>
			<Select
				label={t("digests.from")}
				groups={[
					{
						// Not "stream": a group's id and its options' share one set.
						id: "first",
						label: "",
						options: [
							{ id: "stream", label: streamChoiceLabel(sources.data) },
							{ id: "today", label: t("view.today") },
							// While articles are picked (product §8).
							...(picks || chosen.view === "picked"
								? [
										{
											id: "picked",
											label: t("digests.picked", { count: picks ?? 0 }),
										},
									]
								: []),
						],
					},
					...groups.filter((g) => g.options.length > 0),
					{
						id: "last",
						label: "",
						options: [{ id: "pickArticles", label: t("digests.pickArticles") }],
					},
				]}
				value={choiceKey(choice)}
				onChange={(key) =>
					key === "pickArticles" ? onPickArticles() : change(choiceOf(key))
				}
			/>
			<p className={styles.found} role="status">
				{estimate.isError ? (
					<>
						{estimate.error.message}
						{estimate.error instanceof ApiError && (
							<SetupLinks code={estimate.error.code} />
						)}
					</>
				) : found?.stories === 0 ? (
					t("digests.none")
				) : found ? (
					coverage(found, choice.view === "picked", locale).map((line) => (
						<span key={line} className={styles.line}>
							{line}
						</span>
					))
				) : null}
			</p>
			{asking ? (
				<>
					<p id={bigId}>
						{t("digests.big", { size: sizeLabel(asking, locale) })}
					</p>
					<DialogActions>
						<Button onPress={cancel}>{t("digests.cancel")}</Button>
						<Button
							variant="primary"
							autoFocus
							onPress={() => write(true)}
							aria-describedby={bigId}
						>
							{t("digests.writeAnyway")}
						</Button>
					</DialogActions>
				</>
			) : (
				<div className={styles.dialogActions} ref={actions}>
					{estimateText && (
						<span id={estimateId} className={styles.estimate}>
							{estimateText}
						</span>
					)}
					{isStreaming ? (
						<Button autoFocus onPress={stop}>
							{t("digests.stop")}
						</Button>
					) : (
						<Button onPress={onCancel}>{t("digests.cancel")}</Button>
					)}
					<Button
						variant="primary"
						isDisabled={!found?.stories || isStreaming}
						onPress={() => write(false)}
						aria-describedby={estimateText ? estimateId : undefined}
					>
						{t("digests.write")}
					</Button>
				</div>
			)}
			{run?.status === "failed" && (
				<p className={styles.failed} role="alert">
					{run.error.message}
					<SetupLinks code={run.error.code} />
				</p>
			)}
			{isStreaming && (
				<p className={styles.muted} role="status">
					{t("digests.writing")}
				</p>
			)}
		</>
	);
}
