// SPDX-License-Identifier: AGPL-3.0-only

import {
	useIsMutating,
	useMutation,
	useQueryClient,
} from "@tanstack/react-query";
import { useEffect, useId, useMemo, useRef, useState } from "react";
import { useLocale } from "react-aria-components";
import { ApiError, api, problemMessage } from "../../lib/api";
import type { TopicSuggestion, TopicSuggestions } from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Checkbox } from "../../ui/Checkbox";
import { DialogActions } from "../../ui/Dialog";
import { showToast } from "../../ui/toasts";
import { formatUsd } from "../ai/usage";
import { isNetworkError, STATUS_KEY } from "../status/status";
import { toastFailure } from "../status/toastFailure";
import { SetupLinks } from "../summary/SummaryCard";
import styles from "./Suggestions.module.css";
import {
	headlinesRead,
	initiallyUnticked,
	reviewed,
	topicFromCard,
} from "./suggestionCards";
import { SUGGESTIONS_KEY, useSuggestions } from "./suggestions";
import { ReviewSuggestionDialog } from "./TopicButtons";
import { TOPICS_KEY } from "./topics";

const SUGGEST_KEY = ["topic-suggestions", "call"] as const;

/** The Suggest topics dialog: what no topic covers yet, a call for new
    suggestions, and a card for each pending one. */
export function SuggestionsDialog({ onClose }: { onClose: () => void }) {
	const queryClient = useQueryClient();
	const { locale } = useLocale();
	const query = useSuggestions();
	const data = query.data;
	const suggest = useMutation({
		mutationKey: SUGGEST_KEY,
		// Only starts the call, which runs on in the background: a request
		// held open for it would be cut by proxies and sleeping phones.
		mutationFn: () => api("post", "/api/topics/suggestions"),
		// Running until the server says otherwise, which it is asked every
		// second meanwhile: a second press makes no second call.
		onSuccess: (call) =>
			queryClient.setQueryData<TopicSuggestions>(
				SUGGESTIONS_KEY,
				(old) => old && { ...old, call },
			),
		onSettled: () => {
			void queryClient.invalidateQueries({ queryKey: SUGGESTIONS_KEY });
		},
	});
	const call = data?.call;
	// Also one started before the dialog was closed and opened again, or
	// the automatic one.
	const isRunning =
		useIsMutating({ mutationKey: SUGGEST_KEY }) > 0 || call?.running === true;
	// A call that ended changes the sidebar count and the System page.
	const wasRunning = useRef(false);
	useEffect(() => {
		if (wasRunning.current && !call?.running) {
			void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
		}
		wasRunning.current = call?.running === true;
	}, [call?.running, queryClient]);
	// Refused at once, or the problem the last call ended with.
	const error =
		suggest.error instanceof ApiError
			? { message: suggest.error.message, code: suggest.error.code }
			: !isRunning && call?.error
				? {
						message: problemMessage(
							call.error.code,
							call.error.detail,
							call.error.said,
						),
						code: call.error.code,
					}
				: null;
	// Said until the next call.
	const foundNone = !isRunning && !error && call?.found === 0;

	if (query.isError && !data) {
		return (
			<>
				<p role="alert" className={styles.failure}>
					{t("suggestions.loadFailed")}
				</p>
				<DialogActions>
					<Button onPress={() => void query.refetch()}>
						{t("summary.retry")}
					</Button>
					<Button onPress={onClose}>{t("dialog.close")}</Button>
				</DialogActions>
			</>
		);
	}
	if (!data) return <p>{t("savedSearch.loading")}</p>;
	const count = data.uncovered.toLocaleString(locale);
	return (
		<div className={styles.suggestions}>
			<p className={styles.help}>
				{data.uncovered
					? plural("suggestions.uncovered", data.uncovered, { count })
					: t("suggestions.allCovered")}
			</p>
			<div className={styles.suggestBar}>
				<Button
					variant="primary"
					isDisabled={!data.uncovered}
					// Not disabled while running, which would drop its focus.
					onPress={() => isRunning || suggest.mutate()}
				>
					{t("suggestions.suggest")}
				</Button>
				{data.last_call && (
					<span className={styles.help}>
						{data.last_call.cost === null
							? t("suggestions.used", {
									tokens: data.last_call.tokens.toLocaleString(locale),
								})
							: t("suggestions.usedCost", {
									tokens: data.last_call.tokens.toLocaleString(locale),
									cost: formatUsd(data.last_call.cost, locale),
								})}
					</span>
				)}
				{/* Always there, so that what it says is announced. */}
				<p role="status" className={styles.help}>
					{isRunning
						? plural("suggestions.reading", headlinesRead(data.uncovered), {
								count: headlinesRead(data.uncovered).toLocaleString(locale),
							})
						: foundNone
							? t("suggestions.noneFound")
							: ""}
				</p>
			</div>
			{query.isError && (
				<p role="alert" className={styles.failure}>
					{t("suggestions.loadFailed")}
				</p>
			)}
			{error && (
				<div className={styles.suggestFailed}>
					<p role="alert" className={styles.failure}>
						{error.message}
						<SetupLinks code={error.code} />
					</p>
					<Button onPress={() => isRunning || suggest.mutate()}>
						{t("summary.retry")}
					</Button>
				</div>
			)}
			{data.suggestions.length > 0 && (
				<ul className={styles.cards}>
					{data.suggestions.map((suggestion) => (
						<li key={suggestion.id}>
							<Card suggestion={suggestion} />
						</li>
					))}
				</ul>
			)}
			<DialogActions>
				<Button onPress={onClose}>{t("dialog.close")}</Button>
			</DialogActions>
		</div>
	);
}

/** One suggestion: what it is, what it would tag, its examples to untick,
    and Add, Review or Dismiss. */
function Card({ suggestion }: { suggestion: TopicSuggestion }) {
	const queryClient = useQueryClient();
	const { locale } = useLocale();
	const heading = useId();
	// The model's ✗ are near misses: saved, one would lift the topic's
	// threshold past it, so they start unticked.
	const [unticked, setUnticked] = useState<ReadonlySet<number>>(() =>
		initiallyUnticked(suggestion),
	);
	const [nameTaken, setNameTaken] = useState(false);
	const [isReviewing, setReviewing] = useState(false);
	const refresh = () => {
		void queryClient.invalidateQueries({ queryKey: SUGGESTIONS_KEY });
		void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
	};
	const add = useMutation({
		mutationFn: () =>
			api("post", "/api/topics", { body: topicFromCard(suggestion, unticked) }),
		onMutate: () => setNameTaken(false),
		onSuccess: ({ topic, similar_to }) => {
			refresh();
			void queryClient.invalidateQueries({ queryKey: TOPICS_KEY });
			showToast(
				similar_to
					? t("topic.similar", { name: topic.name, other: similar_to.name })
					: t("topic.saved", { name: topic.name }),
			);
		},
		onError: (error) => {
			const code = error instanceof ApiError ? error.code : null;
			if (code === "topic_name_taken") setNameTaken(true);
			else if (code === "not_found") {
				// Added or dismissed elsewhere, or an example's article deleted:
				// the list says which.
				refresh();
				showToast(t("suggestion.notAdded"));
			} else toastFailure(error, t("topic.saveFailed"));
		},
	});
	const dismiss = useMutation({
		mutationFn: () =>
			api("delete", "/api/topics/suggestions/{suggestion_id}", {
				path: { suggestion_id: suggestion.id },
			}),
		// Gone already is as good.
		onSettled: refresh,
		onError: (error) => {
			if (
				!isNetworkError(error) &&
				!(error instanceof ApiError && error.code === "not_found")
			)
				showToast(t("suggestion.dismissFailed"));
		},
	});
	const toggle = (id: number, isTicked: boolean) => {
		const next = new Set(unticked);
		if (isTicked) next.delete(id);
		else next.add(id);
		setUnticked(next);
	};
	const examples = (belongs: boolean) =>
		suggestion.examples.filter((example) => example.belongs === belongs);
	// Until the list drops the card, which follows a success.
	const busy =
		add.isPending || dismiss.isPending || add.isSuccess || dismiss.isSuccess;
	const toReview = useMemo(
		() => reviewed(suggestion, unticked),
		[suggestion, unticked],
	);
	return (
		<article className={styles.card} aria-labelledby={heading}>
			<h3 id={heading} className={styles.cardName} dir="auto">
				{suggestion.name}
			</h3>
			{suggestion.description && <p dir="auto">{suggestion.description}</p>}
			{suggestion.keywords && (
				<p className={styles.help} dir="auto">
					{t("suggestion.keywords", { keywords: suggestion.keywords })}
				</p>
			)}
			{suggestion.tagged !== null && (
				<p className={styles.help}>
					{plural("suggestion.wouldTag", suggestion.tagged, {
						count: suggestion.tagged.toLocaleString(locale),
					})}
				</p>
			)}
			{suggestion.similar_to && (
				<p className={styles.warning}>
					{t("suggestion.similar", { other: suggestion.similar_to.name })}
				</p>
			)}
			{[true, false].map(
				(belongs) =>
					examples(belongs).length > 0 && (
						<fieldset key={String(belongs)} className={styles.examples}>
							<legend className={styles.legend}>
								{t(belongs ? "topic.belongs" : "topic.notBelongs")}
							</legend>
							{examples(belongs).map((example) => (
								<Checkbox
									key={example.item_id}
									isSelected={!unticked.has(example.item_id)}
									onChange={(isTicked) => toggle(example.item_id, isTicked)}
								>
									<span dir="auto">{example.title}</span>
								</Checkbox>
							))}
						</fieldset>
					),
			)}
			{nameTaken && (
				<p role="alert" className={styles.failure}>
					{t("topic.nameTaken")}
				</p>
			)}
			<div className={styles.cardActions}>
				<Button onPress={() => dismiss.mutate()} isDisabled={busy}>
					{t("suggestion.dismiss")}
				</Button>
				<Button onPress={() => setReviewing(true)} isDisabled={busy}>
					{t("suggestion.reviewButton")}
				</Button>
				<Button
					variant="primary"
					onPress={() => add.mutate()}
					isDisabled={busy}
				>
					{t("suggestion.add")}
				</Button>
			</div>
			{isReviewing && (
				<ReviewSuggestionDialog
					suggestion={toReview}
					onClose={() => setReviewing(false)}
				/>
			)}
		</article>
	);
}
