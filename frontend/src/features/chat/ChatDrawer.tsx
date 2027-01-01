// SPDX-License-Identifier: AGPL-3.0-only

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
	type Dispatch,
	type SetStateAction,
	useEffect,
	useLayoutEffect,
	useRef,
	useState,
} from "react";
import {
	type KeyboardEvent as TextKeyboardEvent,
	useLocale,
} from "react-aria-components";
import { api } from "../../lib/api";
import type { Chat, ChatMessage, Item } from "../../lib/apiTypes";
import { IS_DEMO } from "../../lib/demo";
import { t } from "../../lib/i18n";
import { isComposingPress } from "../../lib/keys";
import { useChatStream } from "../../lib/useChatStream";
import { Button } from "../../ui/Button";
import {
	Dialog,
	DialogActions,
	DialogQuestion,
	DialogTrigger,
} from "../../ui/Dialog";
import { Drawer } from "../../ui/Drawer";
import { IconButton } from "../../ui/IconButton";
import {
	CopyIcon,
	PencilIcon,
	RefreshIcon,
	TrashIcon,
	XIcon,
} from "../../ui/icons/icons";
import { TextField } from "../../ui/TextField";
import { copyText } from "../reader/clipboard";
import { RenderedMarkdown } from "../reader/RenderedMarkdown";
import { ModelNote, SetupLinks, useModelShown } from "../summary/SummaryCard";
import { sizeLabel } from "../summary/summary";
import type { SummarySize } from "../summary/useSummarize";
import styles from "./Chat.module.css";

/** The turn an edit or a regeneration replaces, by its question. */
type Turn = { index: number; question: string };

type Asked =
	| { action: "ask"; question: string }
	| { action: "edit"; question: string; replaces: Turn }
	| { action: "regenerate"; replaces: Turn };

/** What was asked for but not sent: it stays when the drawer closes. */
type Draft = {
	question: string;
	/** The last question, which the box holds to send it again changed. */
	editing: Turn | null;
	/** The question a long conversation waits to send, with its size. */
	asking: { body: Asked; text: string; size: SummarySize } | null;
	/** The question whose answer failed, with the last answer's time before
	    it: the server may have stored an answer all the same. */
	failed: { text: string; before: string | undefined } | null;
};

const chatKey = (id: number) => ["chat", id] as const;

/** The article's chat, a drawer at the reader's end edge (the whole screen
    on a phone): its saved conversation, then a question box. An answer
    streams in with Stop; a question that got no answer goes back to the box.
    A long conversation asks once before it is sent.
    Its own chunk (architecture §14). */
export function ChatDrawer({
	item,
	lang,
	isOpen,
	onOpenChange,
}: {
	item: Item;
	/** The output language new answers are written in. */
	lang: string | undefined;
	isOpen: boolean;
	onOpenChange: (isOpen: boolean) => void;
}) {
	const [draft, setDraft] = useState<Draft>({
		question: "",
		editing: null,
		asking: null,
		failed: null,
	});
	return (
		<Drawer
			label={t("chat.title")}
			side="end"
			isOpen={isOpen}
			onOpenChange={onOpenChange}
		>
			<Conversation
				item={item}
				lang={lang}
				draft={draft}
				setDraft={setDraft}
				onClose={() => onOpenChange(false)}
			/>
		</Drawer>
	);
}

function Conversation({
	item,
	lang,
	draft: { question, editing, asking, failed },
	setDraft,
	onClose,
}: {
	item: Item;
	lang: string | undefined;
	draft: Draft;
	setDraft: Dispatch<SetStateAction<Draft>>;
	onClose: () => void;
}) {
	const queryClient = useQueryClient();
	const chat = useQuery({
		queryKey: chatKey(item.id),
		queryFn: ({ signal }) =>
			api("get", "/api/items/{item_id}/chat", {
				signal,
				path: { item_id: item.id },
			}),
	});
	const stream = useChatStream();
	const change = (changed: Partial<Draft>) =>
		setDraft((draft) => ({ ...draft, ...changed }));
	// A question that wasn't sent goes back to the box, before what was typed
	// there meanwhile.
	const giveBack = (text: string) =>
		setDraft((draft) => ({
			...draft,
			question: draft.question ? `${text}\n\n${draft.question}` : text,
		}));
	// The question being answered, and whether its answer replaces the last.
	const [pending, setPending] = useState<{
		question: string;
		replaces: boolean;
	} | null>(
		asking && {
			question: asking.text,
			replaces: asking.body.action !== "ask",
		},
	);
	const box = useRef<HTMLInputElement & HTMLTextAreaElement>(null);
	const end = useRef<HTMLDivElement>(null);
	const list = useRef<HTMLDivElement>(null);
	// How far down the conversation its bottom edge shows, at which height.
	const view = useRef({ edge: 0, height: 0 });
	const messages = chat.data?.messages ?? [];
	const last = messages.length - 1;
	const lastTurn: Turn = {
		index: last - 1,
		question: messages[last - 1]?.content ?? "",
	};
	// Once another tab or device asked since, what the box holds is a new
	// question: an edit would drop theirs.
	const isEditing =
		editing?.index === lastTurn.index && editing.question === lastTurn.question;

	const setMessages = (
		keep: (stored: ChatMessage[]) => ChatMessage[],
		added: ChatMessage[],
	) =>
		queryClient.setQueryData<Chat>(chatKey(item.id), (stored) => ({
			text_changed: stored?.text_changed ?? false,
			messages: [...keep(stored?.messages ?? []), ...added],
		}));

	const run = (body: Asked, text: string, confirmed = false) => {
		const replaces = body.action !== "ask";
		let isAsking = false;
		const before = messages[last]?.created_at;
		change({ asking: null, failed: null });
		setPending({ question: text, replaces });
		// The button pressed goes while the answer is written.
		box.current?.focus();
		stream.start(`/api/items/${item.id}/chat`, {
			body: confirmed ? { ...body, confirmed } : body,
			onConfirm: (data) => {
				isAsking = true;
				change({ asking: { body, text, size: data as SummarySize } });
			},
			onDone: (data) => {
				const { index, message } = data as {
					index: number;
					message: ChatMessage;
				};
				// Stored: the conversation shows it from now on, in place of
				// what it replaced.
				setPending(null);
				change({ editing: null });
				setMessages(
					(stored) => stored.slice(0, index - 1),
					[
						{
							role: "user",
							content: text,
							status: "done",
							created_at: message.created_at,
						},
						message,
					],
				);
			},
			onEnd: ({ status, text: written }) => {
				const partial = written.trim();
				if (status === "stopped" && partial) {
					// The server keeps what was written, marked stopped, once it
					// sees the request go: shown as such now, since reading the
					// conversation back right away could come before that.
					change({ editing: null });
					setMessages(
						(stored) => (replaces ? stored.slice(0, -2) : stored),
						[
							{ role: "user", content: text, status: "done", created_at: "" },
							{
								role: "assistant",
								content: partial,
								status: "stopped",
								created_at: "",
								lang,
							},
						],
					);
				} else if (status !== "done" && body.action !== "regenerate") {
					// Nothing stored without an answer: the question can be sent
					// again (the last answer, not replaced, shows again).
					giveBack(text);
				}
				if (status === "failed") {
					change({ failed: { text, before } });
					// The conversation may have changed meanwhile (another tab).
					void queryClient.invalidateQueries({ queryKey: chatKey(item.id) });
				}
				if (status === "stopped") box.current?.focus();
				// The question stays in view while the reader is asked.
				if (!isAsking) setPending(null);
			},
		});
	};

	// The answer was stored, and only the connection lost: the question isn't
	// left in the box, where Enter would pay for it again.
	const answered = messages[last];
	const isStored =
		failed !== null &&
		answered?.role === "assistant" &&
		answered.status === "done" &&
		answered.created_at !== failed.before &&
		lastTurn.question === failed.text;
	const { clear: clearFailure } = stream;
	useEffect(() => {
		if (!isStored) return;
		clearFailure();
		setDraft((draft) => {
			const text = draft.failed?.text ?? "";
			const isBack =
				draft.question === text || draft.question.startsWith(`${text}\n\n`);
			return {
				...draft,
				failed: null,
				editing: null,
				question: isBack
					? draft.question.slice(text.length).trimStart()
					: draft.question,
			};
		});
	}, [isStored, clearFailure, setDraft]);

	const dontSend = () => {
		if (asking && asking.body.action !== "regenerate") giveBack(asking.text);
		change({ asking: null });
		setPending(null);
		box.current?.focus();
	};
	const edit = () => {
		change({ editing: lastTurn, question: lastTurn.question });
		box.current?.focus();
	};
	const cancelEdit = () => {
		change({ editing: null, question: "" });
		box.current?.focus();
	};
	const clear = useMutation({
		mutationFn: () =>
			api("delete", "/api/items/{item_id}/chat", {
				path: { item_id: item.id },
			}),
		onSuccess: () => {
			change({ editing: null });
			queryClient.setQueryData<Chat>(chatKey(item.id), {
				messages: [],
				text_changed: false,
			});
		},
	});
	const canAct = !stream.isStreaming && !asking && !clear.isPending;
	const send = () => {
		const text = question.trim();
		if (!text || !canAct) return;
		change({ question: "" });
		run(
			isEditing
				? { action: "edit", question: text, replaces: lastTurn }
				: { action: "ask", question: text },
			text,
		);
	};
	// Clear goes with what it cleared: the box takes the focus.
	const wasEmpty = useRef(true);
	useEffect(() => {
		if (!wasEmpty.current && messages.length === 0) box.current?.focus();
		wasEmpty.current = messages.length === 0;
	}, [messages.length]);

	// The newest message stays in view as an answer streams in.
	const streamed = stream.run?.status === "streaming" ? stream.run.text : "";
	useLayoutEffect(() => {
		if (streamed || pending || asking || messages.length)
			end.current?.scrollIntoView({ block: "end" });
		if (list.current) view.current = viewOf(list.current);
	}, [streamed, pending, asking, messages.length]);

	// The conversation's bottom edge stays where it was when its height
	// changes: a phone's keyboard that opens, closes or shows another row,
	// a question box that grows. A browser keeps the top edge instead.
	useEffect(() => {
		const element = list.current;
		if (!element) return;
		view.current = viewOf(element);
		const observer = new ResizeObserver(() => {
			element.scrollTop = view.current.edge - element.clientHeight;
			view.current = viewOf(element);
		});
		observer.observe(element);
		return () => observer.disconnect();
	}, []);

	// Enter sends; Shift+Enter starts a new line, as does Enter while an
	// input method composes.
	const onKeyDown = (event: TextKeyboardEvent) => {
		if (
			event.key === "Enter" &&
			!event.shiftKey &&
			!isComposingPress(event.nativeEvent)
		) {
			event.preventDefault();
			send();
			return;
		}
		// Escape still closes the drawer.
		event.continuePropagation();
	};
	const failure = stream.run?.status === "failed" ? stream.run.error : null;
	const shown = pending?.replaces ? messages.slice(0, -2) : messages;
	const answer = shown.at(-1);
	const [isModelShown] = useModelShown();
	const { locale } = useLocale();
	const model =
		isModelShown && answer?.role === "assistant" ? answer.model : null;

	return (
		<div className={styles.panel}>
			<div className={styles.header}>
				<h2 className={styles.title}>{t("chat.title")}</h2>
				<div className={styles.tools}>
					{messages.length > 0 && !pending && !isEditing && (
						<DialogTrigger onOpenChange={() => clear.reset()}>
							<IconButton
								label={t("chat.clear")}
								icon={<TrashIcon />}
								isDisabled={IS_DEMO}
							/>
							<Dialog title={t("chat.clearTitle")} role="alertdialog">
								{(close) => (
									<>
										<DialogQuestion>{t("chat.clearText")}</DialogQuestion>
										{clear.isError && (
											<p role="alert" className={styles.error}>
												{clear.error.message}
											</p>
										)}
										<DialogActions>
											<Button onPress={close}>{t("dialog.cancel")}</Button>
											<Button
												variant="danger"
												isPending={clear.isPending}
												onPress={() =>
													clear.mutate(undefined, { onSuccess: close })
												}
											>
												{t("chat.clearConfirm")}
											</Button>
										</DialogActions>
									</>
								)}
							</Dialog>
						</DialogTrigger>
					)}
					<IconButton
						label={t("chat.close")}
						icon={<XIcon />}
						onPress={onClose}
					/>
				</div>
			</div>
			<div
				ref={list}
				className={styles.messages}
				onScroll={({ currentTarget: element }) => {
					const { height } = view.current;
					// In a list grown taller, it is the browser's own scroll, which
					// can come before the observer, and Safari's short of the end.
					if (element.clientHeight <= height)
						view.current = { edge: element.scrollTop + height, height };
				}}
			>
				{chat.data?.text_changed && (
					<p className={styles.note}>{t("chat.textChanged")}</p>
				)}
				{chat.isError && (
					<p role="alert" className={styles.error}>
						{chat.error.message}
					</p>
				)}
				{shown.map((message, index) => (
					<div
						// The conversation only changes at its end.
						// biome-ignore lint/suspicious/noArrayIndexKey: see above
						key={index}
						className={message.role === "user" ? styles.asked : undefined}
					>
						<Message
							message={message}
							url={item.url}
							lang={message.lang ?? lang}
						/>
						{canAct && (
							<div className={styles.actions}>
								<IconButton
									// Told apart by their turn's number.
									label={t(
										message.role === "user"
											? "chat.copyQuestion"
											: "chat.copyAnswer",
										{ n: Math.floor(index / 2) + 1 },
									)}
									icon={<CopyIcon />}
									onPress={() =>
										void copyText(message.content, t("chat.copied"))
									}
								/>
								{index === last - 1 && (
									<IconButton
										label={t("chat.edit")}
										icon={<PencilIcon />}
										isDisabled={IS_DEMO}
										onPress={edit}
									/>
								)}
								{index === last && !isEditing && (
									<IconButton
										label={t("chat.regenerate")}
										icon={<RefreshIcon />}
										isDisabled={IS_DEMO}
										onPress={() =>
											run(
												{ action: "regenerate", replaces: lastTurn },
												lastTurn.question,
											)
										}
									/>
								)}
							</div>
						)}
					</div>
				))}
				{!pending && model && (
					<ModelNote model={model} className={styles.model} />
				)}
				{pending && (
					<>
						<div className={styles.asked}>
							<Message
								message={{ role: "user", content: pending.question }}
								url={item.url}
								lang={lang}
							/>
						</div>
						{!asking && (
							<Message
								message={{ role: "assistant", content: streamed }}
								url={item.url}
								lang={lang}
								isStreaming
							/>
						)}
					</>
				)}
				{asking && (
					<div role="alert" className={styles.asking}>
						<p className={styles.error}>
							{t("chat.big", { size: sizeLabel(asking.size, locale) })}
						</p>
						<div className={styles.tools}>
							<Button onPress={() => run(asking.body, asking.text, true)}>
								{t("chat.send")}
							</Button>
							<Button onPress={dontSend}>{t("summary.notNow")}</Button>
						</div>
					</div>
				)}
				{failure && (
					<p role="alert" className={styles.error}>
						{failure.message}
						<SetupLinks code={failure.code} />
					</p>
				)}
				<div ref={end} />
			</div>
			<div className={styles.composer}>
				{isEditing && !pending && (
					<div className={styles.editing}>
						<span>{t("chat.editing")}</span>
						<Button onPress={cancelEdit}>{t("dialog.cancel")}</Button>
					</div>
				)}
				<div className={styles.box}>
					<TextField
						onKeyDown={onKeyDown}
						boxRef={box}
						label={t("chat.question")}
						isMultiline
						isDisabled={IS_DEMO}
						value={question}
						onChange={(question) => change({ question })}
						autoFocus
					/>
				</div>
				{stream.isStreaming ? (
					<Button onPress={stream.stop}>{t("chat.stop")}</Button>
				) : (
					<Button
						variant="primary"
						isDisabled={IS_DEMO || asking !== null}
						onPress={send}
					>
						{t("chat.send")}
					</Button>
				)}
			</div>
		</div>
	);
}

function viewOf(element: HTMLElement) {
	const height = element.clientHeight;
	return { edge: element.scrollTop + height, height };
}

/** A question as typed, or an answer rendered from its Markdown, at most
    once per frame while it streams. */
function Message({
	message,
	url,
	lang,
	isStreaming = false,
}: {
	message: Pick<ChatMessage, "role" | "content">;
	url: string;
	lang: string | undefined;
	isStreaming?: boolean;
}) {
	if (message.role === "user") {
		return (
			<p className={styles.question} dir="auto">
				{message.content}
			</p>
		);
	}
	return (
		<RenderedMarkdown
			className={styles.answer}
			markdown={message.content}
			url={url}
			lang={lang}
			isStreaming={isStreaming}
		/>
	);
}
