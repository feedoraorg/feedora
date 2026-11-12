import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
	useEffect,
	useId,
	useLayoutEffect,
	useMemo,
	useRef,
	useState,
} from "react";
import type { KeyboardEvent as TextKeyboardEvent } from "react-aria-components";
import { api } from "../../lib/api";
import type { Chat, ChatMessage, Item } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { useChatStream } from "../../lib/useChatStream";
import { Button } from "../../ui/Button";
import { Dialog, DialogActions, DialogTrigger } from "../../ui/Dialog";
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
import type { Labels } from "../reader/markdown";
import { loadMarkdown, markdownModule } from "../reader/reader";
import { ModelNote, SetupLinks, useModelShown } from "../summary/SummaryCard";
import styles from "./Chat.module.css";

const chatKey = (id: number) => ["chat", id] as const;

const labels = (): Labels => ({
	copy: t("reader.copy"),
	video: (host) => t("reader.video", { host }),
	image: t("reader.openImage"),
});

/** The article's chat, a drawer at the reader's end edge (the whole screen
    on a phone): its saved conversation, then a question box. An answer
    streams in with Stop; a question that got no answer goes back to the box.
    Its own chunk (architecture §14). */
export function ChatDrawer({
	item,
	lang,
	isOpen,
	onOpenChange,
}: {
	item: Item;
	/** The output language answers are written in. */
	lang: string | undefined;
	isOpen: boolean;
	onOpenChange: (isOpen: boolean) => void;
}) {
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
				onClose={() => onOpenChange(false)}
			/>
		</Drawer>
	);
}

function Conversation({
	item,
	lang,
	onClose,
}: {
	item: Item;
	lang: string | undefined;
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
	const [question, setQuestion] = useState("");
	// The question being answered, and whether its answer replaces the last.
	const [pending, setPending] = useState<{
		question: string;
		replaces: boolean;
	} | null>(null);
	// The box holds the last question, to send it again changed.
	const [isEditing, setEditing] = useState(false);
	const box = useRef<HTMLInputElement & HTMLTextAreaElement>(null);
	const end = useRef<HTMLDivElement>(null);
	const messages = chat.data?.messages ?? [];
	const last = messages.length - 1;

	const setMessages = (
		keep: (stored: ChatMessage[]) => ChatMessage[],
		added: ChatMessage[],
	) =>
		queryClient.setQueryData<Chat>(chatKey(item.id), (stored) => ({
			text_changed: stored?.text_changed ?? false,
			messages: [...keep(stored?.messages ?? []), ...added],
		}));

	const run = (
		body:
			| { action: "ask" | "edit"; question: string }
			| { action: "regenerate" },
		text: string,
	) => {
		const replaces = body.action !== "ask";
		setPending({ question: text, replaces });
		// The button pressed goes while the answer is written.
		box.current?.focus();
		stream.start(`/api/items/${item.id}/chat`, {
			body,
			onDone: (data) => {
				const { index, message } = data as {
					index: number;
					message: ChatMessage;
				};
				// Stored: the conversation shows it from now on, in place of
				// what it replaced.
				setPending(null);
				setEditing(false);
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
					setEditing(false);
					setMessages(
						(stored) => (replaces ? stored.slice(0, -2) : stored),
						[
							{ role: "user", content: text, status: "done", created_at: "" },
							{
								role: "assistant",
								content: partial,
								status: "stopped",
								created_at: "",
							},
						],
					);
				} else if (status !== "done" && body.action !== "regenerate") {
					// Nothing stored without an answer: the question can be sent
					// again (the last answer, not replaced, shows again).
					setQuestion((typed) => typed || text);
				}
				if (status === "failed") {
					// The conversation may have changed meanwhile (another tab).
					void queryClient.invalidateQueries({ queryKey: chatKey(item.id) });
				}
				if (status === "stopped") box.current?.focus();
				setPending(null);
			},
		});
	};

	const send = () => {
		const text = question.trim();
		if (!text || stream.isStreaming || clear.isPending) return;
		setQuestion("");
		run({ action: isEditing ? "edit" : "ask", question: text }, text);
	};
	const edit = () => {
		setEditing(true);
		setQuestion(messages[last - 1]?.content ?? "");
		box.current?.focus();
	};
	const cancelEdit = () => {
		setEditing(false);
		setQuestion("");
		box.current?.focus();
	};
	const clear = useMutation({
		mutationFn: () =>
			api("delete", "/api/items/{item_id}/chat", {
				path: { item_id: item.id },
			}),
		onSuccess: () => {
			setEditing(false);
			queryClient.setQueryData<Chat>(chatKey(item.id), {
				messages: [],
				text_changed: false,
			});
		},
	});
	// Clear goes with what it cleared: the box takes the focus.
	const wasEmpty = useRef(true);
	useEffect(() => {
		if (!wasEmpty.current && messages.length === 0) box.current?.focus();
		wasEmpty.current = messages.length === 0;
	}, [messages.length]);

	// The newest message stays in view as an answer streams in.
	const streamed = stream.run?.status === "streaming" ? stream.run.text : "";
	useLayoutEffect(() => {
		if (streamed || pending || messages.length)
			end.current?.scrollIntoView({ block: "end" });
	}, [streamed, pending, messages.length]);

	// Enter sends; Shift+Enter starts a new line, as does Enter while an
	// input method composes.
	const onKeyDown = (event: TextKeyboardEvent) => {
		if (
			event.key === "Enter" &&
			!event.shiftKey &&
			!event.nativeEvent.isComposing &&
			// Safari's Enter that ends a composition.
			event.nativeEvent.keyCode !== 229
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
	const canAct = !stream.isStreaming && !clear.isPending;
	const answer = shown.at(-1);
	const [isModelShown] = useModelShown();
	const model =
		isModelShown && answer?.role === "assistant" ? answer.model : null;
	const id = useId();

	return (
		<div className={styles.panel}>
			<div className={styles.header}>
				<h2 className={styles.title}>{t("chat.title")}</h2>
				<div className={styles.tools}>
					{messages.length > 0 && !stream.isStreaming && !isEditing && (
						<DialogTrigger onOpenChange={() => clear.reset()}>
							<IconButton label={t("chat.clear")} icon={<TrashIcon />} />
							<Dialog
								title={t("chat.clearTitle")}
								role="alertdialog"
								aria-describedby={`${id}-clear`}
							>
								{(close) => (
									<>
										<p id={`${id}-clear`}>{t("chat.clearText")}</p>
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
			<div className={styles.messages}>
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
						<Message message={message} url={item.url} lang={lang} />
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
										onPress={edit}
									/>
								)}
								{index === last && !isEditing && (
									<IconButton
										label={t("chat.regenerate")}
										icon={<RefreshIcon />}
										onPress={() =>
											run(
												{ action: "regenerate" },
												messages[last - 1]?.content ?? "",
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
						<Message
							message={{ role: "assistant", content: streamed }}
							url={item.url}
							lang={lang}
							isStreaming
						/>
					</>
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
						value={question}
						onChange={setQuestion}
						autoFocus
					/>
				</div>
				{stream.isStreaming ? (
					<Button onPress={stream.stop}>{t("chat.stop")}</Button>
				) : (
					<Button variant="primary" onPress={send}>
						{t("chat.send")}
					</Button>
				)}
			</div>
		</div>
	);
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
		<Answer
			markdown={message.content}
			url={url}
			lang={lang}
			isStreaming={isStreaming}
		/>
	);
}

function Answer({
	markdown,
	url,
	lang,
	isStreaming,
}: {
	markdown: string;
	url: string;
	lang: string | undefined;
	isStreaming: boolean;
}) {
	const [module, setModule] = useState(markdownModule);
	const body = useRef<HTMLDivElement>(null);
	useEffect(() => {
		if (module) return;
		let current = true;
		loadMarkdown().then(
			(loaded) => current && setModule(loaded),
			// The answer shows as plain text.
			() => {},
		);
		return () => {
			current = false;
		};
	}, [module]);
	const html = useMemo(
		() =>
			module?.renderMarkdown(markdown, url, labels(), { hasImages: false }) ??
			null,
		[module, markdown, url],
	);
	// A code block's Copy button.
	useEffect(() => {
		const element = body.current;
		if (!element) return;
		const onClick = (event: MouseEvent) => {
			const target = event.target instanceof Element ? event.target : null;
			const button = target?.closest("button[data-copy]");
			const code = button?.parentElement?.querySelector("code");
			if (code) void copyText(code.textContent ?? "", t("reader.copied"));
		};
		element.addEventListener("click", onClick);
		return () => element.removeEventListener("click", onClick);
	}, []);
	return (
		<div
			ref={body}
			className={styles.answer}
			lang={lang}
			dir="auto"
			aria-busy={isStreaming || undefined}
			// The renderer escapes raw HTML and keeps only safe link targets
			// (reader/markdown.ts).
			// biome-ignore lint/security/noDangerouslySetInnerHtml: see above
			dangerouslySetInnerHTML={{ __html: html ?? escapeText(markdown) }}
		/>
	);
}

function escapeText(text: string): string {
	return text.replace(
		/[&<>"]/g,
		(c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c] ?? c,
	);
}
