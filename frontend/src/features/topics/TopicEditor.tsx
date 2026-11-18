import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useId, useState } from "react";
import { navigate } from "../../app/router";
import { ApiError, api } from "../../lib/api";
import type { SavedTopic, Topic } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Dialog, DialogActions } from "../../ui/Dialog";
import { TextField } from "../../ui/TextField";
import { showToast } from "../../ui/toasts";
import { ITEM_KEY, ITEMS_KEY } from "../list/items";
import { isNetworkError, STATUS_KEY } from "../status/status";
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

/** Creates a topic, or with `topic` changes or deletes it: the name, the
    description and the keywords it is matched by. */
export function TopicEditor({
	topic,
	onClose,
}: {
	topic?: Topic;
	onClose: () => void;
}) {
	const queryClient = useQueryClient();
	const [name, setName] = useState(topic?.name ?? "");
	const [description, setDescription] = useState(topic?.description ?? "");
	const [keywords, setKeywords] = useState(topic?.keywords ?? "");
	const [nameTaken, setNameTaken] = useState(false);
	const [isDeleting, setDeleting] = useState(false);
	const [marks, setMarks] = useState<Marks>(new Map());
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
				: api("post", "/api/topics", { body });
		},
		networkMode: "always",
		onSuccess: ({ topic: saved, similar_to }: SavedTopic) => {
			onClose();
			void queryClient.invalidateQueries({ queryKey: TOPICS_KEY });
			// Its articles are tagged again in the background: the list and
			// counts follow as far as that has gone.
			void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
			if (topic) {
				void queryClient.invalidateQueries({ queryKey: ITEMS_KEY });
				// The open article shows its topics by name.
				void queryClient.invalidateQueries({ queryKey: ITEM_KEY });
			}
			if (!topic) navigate({ view: "topic", id: saved.id, itemId: null });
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
				await queryClient.refetchQueries({ queryKey: TOPICS_KEY });
				const topics = queryClient.getQueryData<Topic[]>(TOPICS_KEY);
				if (topic && !topics?.some((other) => other.id === topic.id)) {
					onClose();
					navigate({ view: "stream", itemId: null });
					showToast(t("topic.gone"));
				} else {
					// The preview loads again without it, which drops its mark.
					void queryClient.invalidateQueries({ queryKey: PREVIEW_KEY });
					showToast(t("topic.articleGone"));
				}
			} else failed(t("topic.saveFailed"))(error);
		},
	});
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
							variant="danger"
							onPress={() => setDeleting(true)}
							isDisabled={save.isPending}
						>
							{t("savedSearch.delete")}
						</Button>
					)}
					<Button onPress={onClose} isDisabled={save.isPending}>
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
				<DeleteTopic topic={topic} onClose={() => setDeleting(false)} />
			)}
		</>
	);
}

/** The confirmation; once deleted, the stream opens. */
function DeleteTopic({
	topic,
	onClose,
}: {
	topic: Topic;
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
			navigate({ view: "stream", itemId: null });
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
