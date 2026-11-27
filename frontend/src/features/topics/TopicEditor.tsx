import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useEffect, useId, useRef, useState } from "react";
import { openView } from "../../app/router";
import { ApiError, api } from "../../lib/api";
import type { SavedTopic, Topic, TopicSuggestion } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Dialog, DialogActions } from "../../ui/Dialog";
import { TextField } from "../../ui/TextField";
import { showToast } from "../../ui/toasts";
import { ITEM_KEY, ITEMS_KEY } from "../list/items";
import { isNetworkError, STATUS_KEY } from "../status/status";
import { dropDraft, keepDraft, openDraft, savedDraft } from "./drafts";
import { fetchSuggestions, SUGGESTIONS_KEY } from "./suggestions";
import { type Marks, PREVIEW_KEY, TopicPreview } from "./TopicPreview";
import styles from "./Topics.module.css";
import { TOPICS_KEY } from "./topics";

// The API's limits (architecture §10.3).
const MAX_NAME = 100;
const MAX_DESCRIPTION = 1000;
const MAX_KEYWORDS = 500;

/** A failure toast, unless the connection is lost: its banner shows then. */
const failed = (message: string) => (error: unknown) => {
	if (!isNetworkError(error)) showToast(message);
};

/** Creates a topic, from scratch or from a `suggestion` to review, or with
    `topic` changes or deletes it: the name, the description and the keywords
    it is matched by. Closed by Escape, Back or a click outside, it keeps its
    unsaved work for the next open; Cancel, Save and Delete end it. */
export function TopicEditor({
	topic,
	suggestion,
	onClose,
}: {
	topic?: Topic;
	suggestion?: TopicSuggestion;
	onClose: () => void;
}) {
	const queryClient = useQueryClient();
	const subject = topic ?? suggestion;
	const [opened] = useState(() => openDraft(subject));
	// The saved fields it opened on: a draft kept goes once they change.
	const [base] = useState(() => savedDraft(subject));
	// A suggestion's articles show in the preview, wherever they rank.
	const [include] = useState(
		() => suggestion?.examples.map((example) => example.item_id) ?? [],
	);
	const [name, setName] = useState(opened.name);
	const [description, setDescription] = useState(opened.description);
	const [keywords, setKeywords] = useState(opened.keywords);
	const [nameTaken, setNameTaken] = useState(false);
	const [isDeleting, setDeleting] = useState(false);
	const [marks, setMarks] = useState<Marks>(opened.marks);
	// The work so far, kept when the editor closes unless Cancel, Save or
	// Delete ended it.
	const work = useRef(opened);
	work.current = { name, description, keywords, marks };
	const ended = useRef(false);
	const end = () => {
		ended.current = true;
		dropDraft(subject);
	};
	useEffect(
		() => () => {
			if (!ended.current) keepDraft(subject, base, work.current);
		},
		[subject, base],
	);
	const save = useMutation({
		mutationFn: () => {
			const examples = [...marks].map(([item_id, belongs]) => ({
				item_id,
				belongs,
			}));
			const body = { name, description, keywords, examples };
			return topic
				? api("patch", "/api/topics/{topic_id}", {
						path: { topic_id: topic.id },
						body,
					})
				: api("post", "/api/topics", {
						body: suggestion ? { ...body, suggestion_id: suggestion.id } : body,
					});
		},
		networkMode: "always",
		onSuccess: ({ topic: saved, similar_to }: SavedTopic) => {
			end();
			onClose();
			void queryClient.invalidateQueries({ queryKey: TOPICS_KEY });
			if (suggestion)
				void queryClient.invalidateQueries({ queryKey: SUGGESTIONS_KEY });
			// Its articles are tagged again in the background: the list and
			// counts follow as far as that has gone.
			void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
			if (topic) {
				void queryClient.invalidateQueries({ queryKey: ITEMS_KEY });
				// The open article shows its topics by name.
				void queryClient.invalidateQueries({ queryKey: ITEM_KEY });
			}
			// From the Suggest topics dialog, which stays for the other cards.
			if (!topic && !suggestion)
				openView({ view: "topic", id: saved.id, itemId: null });
			showToast(
				similar_to
					? t("topic.similar", { name: saved.name, other: similar_to.name })
					: t("topic.saved", { name: saved.name }),
			);
		},
		onError: async (error) => {
			const code = error instanceof ApiError ? error.code : null;
			if (code === "topic_name_taken") setNameTaken(true);
			else if (code === "not_found") {
				// The topic, or an article marked in the preview, was deleted
				// elsewhere.
				if (suggestion && (await suggestionGone(suggestion.id))) {
					// Added or dismissed elsewhere.
					end();
					onClose();
					showToast(t("suggestion.gone"));
				} else if (topic && (await topicGone(topic.id))) {
					end();
					onClose();
					openView({ view: "stream", itemId: null });
					showToast(t("topic.gone"));
				} else {
					// The preview loads again without it, which drops its mark.
					void queryClient.invalidateQueries({ queryKey: PREVIEW_KEY });
					showToast(t("topic.articleGone"));
				}
			} else failed(t("topic.saveFailed"))(error);
		},
	});
	const topicGone = async (id: number) => {
		await queryClient.refetchQueries({ queryKey: TOPICS_KEY });
		const topics = queryClient.getQueryData<Topic[]>(TOPICS_KEY);
		return !topics?.some((other) => other.id === id);
	};
	/** Only a fresh list can tell: unknown counts as still there. */
	const suggestionGone = async (id: number) => {
		try {
			const found = await queryClient.fetchQuery({
				queryKey: SUGGESTIONS_KEY,
				queryFn: fetchSuggestions,
				staleTime: 0,
			});
			return !found.suggestions.some((other) => other.id === id);
		} catch {
			return false;
		}
	};
	const submit = (event: FormEvent) => {
		event.preventDefault();
		if (name.trim() && !save.isPending) save.mutate();
	};

	return (
		<>
			<form className={styles.form} onSubmit={submit}>
				<TextField
					label={t("saveSearch.name")}
					value={name}
					onChange={(value) => {
						setName(value);
						setNameTaken(false);
					}}
					maxLength={MAX_NAME}
					isRequired
					isInvalid={nameTaken}
					errorMessage={nameTaken ? t("topic.nameTaken") : undefined}
					autoComplete="off"
					autoFocus={!topic}
				/>
				<TextField
					label={t("topic.description")}
					description={t("topic.descriptionHelp")}
					value={description}
					onChange={setDescription}
					maxLength={MAX_DESCRIPTION}
					isMultiline
				/>
				<TextField
					label={t("topic.keywords")}
					description={t("topic.keywordsHelp")}
					value={keywords}
					onChange={setKeywords}
					maxLength={MAX_KEYWORDS}
					autoComplete="off"
				/>
				<TopicPreview
					draft={{ name, description, keywords }}
					topicId={topic?.id}
					include={include}
					marks={marks}
					onShown={(ids) => {
						// Only what the preview shows is taught: marks on rows it
						// no longer lists go.
						const shown = new Set(ids);
						setMarks((marked) =>
							[...marked.keys()].every((id) => shown.has(id))
								? marked
								: new Map([...marked].filter(([id]) => shown.has(id))),
						);
					}}
					onMark={(id, mark) => {
						const next = new Map(marks);
						if (mark === undefined) next.delete(id);
						else next.set(id, mark);
						setMarks(next);
					}}
				/>
				<DialogActions>
					{topic && (
						<Button
							variant="dangerOutline"
							onPress={() => setDeleting(true)}
							isDisabled={save.isPending}
						>
							{t("savedSearch.delete")}
						</Button>
					)}
					<Button
						onPress={() => {
							end();
							onClose();
						}}
						isDisabled={save.isPending}
					>
						{t("dialog.cancel")}
					</Button>
					<Button
						type="submit"
						variant="primary"
						isPending={save.isPending}
						isDisabled={!name.trim()}
					>
						{t("dialog.save")}
					</Button>
				</DialogActions>
			</form>
			{topic && isDeleting && (
				<DeleteTopic
					topic={topic}
					onDeleted={end}
					onClose={() => setDeleting(false)}
				/>
			)}
		</>
	);
}

/** The confirmation; once deleted, the stream opens. */
function DeleteTopic({
	topic,
	onDeleted,
	onClose,
}: {
	topic: Topic;
	onDeleted: () => void;
	onClose: () => void;
}) {
	const queryClient = useQueryClient();
	const id = useId();
	const remove = useMutation({
		mutationFn: () =>
			api("delete", "/api/topics/{topic_id}", {
				path: { topic_id: topic.id },
			}).catch((error: unknown) => {
				// Deleted elsewhere already: what was asked holds.
				if (!(error instanceof ApiError && error.code === "not_found"))
					throw error;
			}),
		networkMode: "always",
		onSuccess: () => {
			onDeleted();
			openView({ view: "stream", itemId: null });
			showToast(t("topic.deleted", { name: topic.name }));
			void queryClient.invalidateQueries({ queryKey: TOPICS_KEY });
			void queryClient.invalidateQueries({ queryKey: ITEM_KEY });
		},
		onError: failed(t("topic.deleteFailed")),
	});
	return (
		<Dialog
			title={t("topic.deleteTitle", { name: topic.name })}
			role="alertdialog"
			aria-describedby={id}
			isOpen
			onOpenChange={(isOpen) => isOpen || onClose()}
		>
			{(close) => (
				<>
					<p id={id}>{t("topic.deleteHelp")}</p>
					<DialogActions>
						<Button onPress={close} isDisabled={remove.isPending}>
							{t("dialog.cancel")}
						</Button>
						<Button
							variant="danger"
							onPress={() => remove.mutate()}
							isPending={remove.isPending}
						>
							{t("topic.deleteConfirm")}
						</Button>
					</DialogActions>
				</>
			)}
		</Dialog>
	);
}
