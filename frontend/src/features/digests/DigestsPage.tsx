import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useLocale } from "react-aria-components";
import { flushSync } from "react-dom";
import { goBack, keepScroll, keptScroll, navigate } from "../../app/router";
import { ApiError, api } from "../../lib/api";
import type { Digest, DigestRow } from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";
import { useMediaQuery } from "../../lib/media";
import { formatDate } from "../../lib/time";
import { type StreamRun, useChatStream } from "../../lib/useChatStream";
import { Button } from "../../ui/Button";
import { Dialog, DialogActions } from "../../ui/Dialog";
import { IconButton } from "../../ui/IconButton";
import {
	ArrowLeftIcon,
	CheckCheckIcon,
	EllipsisIcon,
	HeadphonesIcon,
	PlusIcon,
} from "../../ui/icons/icons";
import { Link } from "../../ui/Link";
import { Menu, MenuItem, MenuTrigger } from "../../ui/Menu";
import { Select } from "../../ui/Select";
import { Toolbar } from "../../ui/Toolbar";
import { showToast } from "../../ui/toasts";
import { formatUsd } from "../ai/usage";
import list from "../list/ItemList.module.css";
import { patchItems } from "../list/items";
import { canListen, listenTo } from "../listen/start";
import { closePlayer, usePlaying } from "../player/player";
import { clearPosition } from "../player/position";
import reader from "../reader/Reader.module.css";
import { RenderedMarkdown } from "../reader/RenderedMarkdown";
import type { PageHeader } from "../settings/SettingsPage";
import { sourceName } from "../sources/sources";
import { useSources } from "../sources/useSources";
import { isNetworkError, STATUS_KEY } from "../status/status";
import { useStatus } from "../status/useStatus";
import { SetupLinks } from "../summary/SummaryCard";
import { sizeLabel } from "../summary/summary";
import type { SummarySize } from "../summary/useSummarize";
import { minutesLabel, stopWatching } from "./audio";
import { DigestAudio } from "./DigestAudio";
import styles from "./Digests.module.css";
import { DigestText } from "./DigestText";
import {
	DAYS,
	DIGESTS_KEY,
	digestKey,
	type FormChoice,
	scopeLabel,
	storeChoice,
	storedChoice,
	useDigest,
	useDigests,
	useEstimate,
} from "./digests";
import { streamed } from "./sections";

// For the app's lazy import (Shell.tsx).
export { PlayerBar } from "../player/PlayerBar";

const ALL = "stream";
const HOME = { view: "digests", id: null, source: null } as const;

/** Digests (product §8), laid out as the Stream: the list of digests and
    the open one, `id`. New digest opens the dialog that writes one, as does
    `source`, a source's Write digest, with that source picked. */
export type DigestsPageProps = {
	id: number | null;
	source: number | null;
	header: PageHeader;
	listClassName?: string;
	readerClassName?: string;
	/** Whether a digest is being written into the reader pane, which a phone
	    then shows. */
	onWriting?: (isWriting: boolean) => void;
};

export function DigestsPage({
	id,
	source,
	header,
	listClassName,
	readerClassName,
	onWriting,
}: DigestsPageProps) {
	const queryClient = useQueryClient();
	const [isNew, setNew] = useState(source !== null);
	// A source's Write digest, once more on this page.
	useEffect(() => {
		if (source !== null) setNew(true);
	}, [source]);
	const open = (isOpen: boolean) => {
		setNew(isOpen);
		// The source's pick is spent once the dialog closes.
		if (!isOpen && source !== null) navigate(HOME, { replace: true });
	};

	// The digest being written: the dialog's until its text starts, then the
	// list's Writing… row and the reader pane's (product §8).
	const stream = useChatStream();
	const [writing, setWriting] = useState<FormChoice | null>(null);
	const pending = useRef<FormChoice | null>(null);
	const shown = useRef(id);
	shown.current = id;
	const picked = useRef(source);
	picked.current = source;
	// As the dialog's closing does: the source's pick is spent.
	const toDigest = (digestId: number | null) => {
		if (picked.current !== null) navigate(HOME, { replace: true });
		if (digestId !== null)
			navigate({ view: "digests", id: digestId, source: null });
		else if (shown.current !== null) navigate(HOME);
	};
	const listPane = useRef<HTMLElement>(null);
	const run = stream.run;
	const hasText = run?.status === "streaming" && run.text !== "";
	useEffect(() => {
		const choice = pending.current;
		if (!hasText || !choice) return;
		pending.current = null;
		setWriting(choice);
		setNew(false);
		toDigest(null);
	});
	// Another digest opened: a failed writing is left behind.
	useEffect(() => {
		if (id !== null && !stream.isStreaming) setWriting(null);
	}, [id, stream.isStreaming]);
	useEffect(() => onWriting?.(writing !== null), [writing, onWriting]);
	const write: Write = (choice, confirmed, onConfirm) => {
		setWriting(null);
		pending.current = choice;
		stream.start("/api/digests", {
			body: { ...choice, confirmed },
			onConfirm: (data) => {
				pending.current = null;
				onConfirm(data as SummarySize);
			},
			onDone: (data) => {
				const { digest } = data as { digest: Digest };
				queryClient.setQueryData(digestKey(digest.id), digest);
				// At once, in place of the Writing… row.
				queryClient.setQueryData<DigestRow[]>(
					DIGESTS_KEY,
					(rows) => rows && [digest, ...rows.filter((r) => r.id !== digest.id)],
				);
				void queryClient.invalidateQueries({ queryKey: DIGESTS_KEY });
				// The sidebar counts it.
				void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
				pending.current = null;
				setNew(false);
				setWriting(null);
				if (shown.current === null) toDigest(digest.id);
			},
			onEnd: ({ status }) => {
				pending.current = null;
				if (status === "stopped") setWriting(null);
			},
		});
	};
	// Its pane gone, the focus goes to the list's first digest, which a
	// phone shows again at once.
	const stop = () => {
		flushSync(() => {
			stream.stop();
			onWriting?.(false);
		});
		listPane.current?.querySelector<HTMLElement>(`.${list.link}`)?.focus();
	};

	// A phone's narrow header has room for its + only.
	const isPhone = useMediaQuery("(width < 768px)");
	const controls = isPhone ? (
		<IconButton
			label={t("digests.new")}
			icon={<PlusIcon />}
			onPress={() => setNew(true)}
		/>
	) : (
		<Button onPress={() => setNew(true)}>
			<PlusIcon />
			{t("digests.new")}
		</Button>
	);
	return (
		<>
			<section
				ref={listPane}
				className={listClassName}
				aria-label={t("view.digests")}
			>
				{header(controls)}
				<DigestList id={id} writing={stream.isStreaming ? writing : null} />
			</section>
			<section className={readerClassName} aria-label={t("digests.pane")}>
				{id !== null ? (
					<DigestView key={id} id={id} />
				) : writing && run ? (
					<WritingView choice={writing} run={run} onStop={stop} />
				) : (
					<>
						<div className={reader.toolbar} />
						<p className={`${reader.content} ${reader.empty}`}>
							{t("digests.select")}
						</p>
					</>
				)}
			</section>
			<Dialog title={t("digests.new")} isOpen={isNew} onOpenChange={open}>
				{(close) => (
					<DigestForm
						source={source}
						// Its failure, until the text starts; then the reader pane's.
						run={writing ? null : run}
						onWrite={write}
						onStop={stream.stop}
						onCancel={close}
					/>
				)}
			</Dialog>
		</>
	);
}

type Write = (
	choice: FormChoice,
	confirmed: boolean,
	onConfirm: (size: SummarySize) => void,
) => void;

/** The scope a digest being written covers, named as its row will be. */
function useScope(choice: FormChoice): Pick<DigestRow, "source" | "days"> {
	const found = useSources().data?.find((s) => s.id === choice.source);
	return {
		source: found ? { id: found.id, title: sourceName(found) } : null,
		days: choice.days,
	};
}

/** The digest being written, its text as it comes, and Stop; or why it
    failed. */
function WritingView({
	choice,
	run,
	onStop,
}: {
	choice: FormChoice;
	run: StreamRun;
	onStop: () => void;
}) {
	const scope = useScope(choice);
	return (
		<>
			<Toolbar label={t("reader.toolbar")} className={reader.toolbar}>
				{run.status === "streaming" && (
					<Button onPress={onStop}>{t("digests.stop")}</Button>
				)}
			</Toolbar>
			<article className={reader.article} aria-label={scopeLabel(scope)}>
				<h2 className={styles.title}>{scopeLabel(scope)}</h2>
				{run.status === "failed" ? (
					<p className={styles.failed} role="alert">
						{run.error.message}
						<SetupLinks code={run.error.code} />
					</p>
				) : (
					<>
						<p className={styles.meta}>{t("digests.writingRow")}</p>
						<RenderedMarkdown
							className={styles.text}
							markdown={streamed(run.text)}
							url=""
							lang={undefined}
							isStreaming
						/>
					</>
				)}
			</article>
		</>
	);
}

function DigestList({
	id,
	writing,
}: {
	id: number | null;
	writing: FormChoice | null;
}) {
	const digests = useDigests();
	const { locale } = useLocale();
	const timeZone = useStatus().data?.time_zone ?? "UTC";
	if (digests.isError)
		return <p className={list.empty}>{digests.error.message}</p>;
	if (!digests.data) return null;
	if (digests.data.length === 0 && !writing)
		return <p className={list.empty}>{t("digests.empty")}</p>;
	return (
		<ul className={list.items}>
			{writing && <WritingRow choice={writing} isCurrent={id === null} />}
			{digests.data.map((digest) => {
				const read = digest.unread === 0;
				return (
					<li key={digest.id} className={list.row}>
						<Link
							href={`/digests/${digest.id}`}
							isCurrent={digest.id === id}
							className={read ? `${list.link} ${list.read}` : list.link}
						>
							{!read && (
								<span
									role="img"
									aria-label={t("list.unread")}
									className={list.dot}
								/>
							)}
							<span className={list.title} dir="auto">
								{scopeLabel(digest)}
							</span>
							<span className={list.meta}>
								{meta(digest, timeZone, locale)}
								{digest.audio_seconds !== null && (
									<span className={styles.length}>
										<HeadphonesIcon />
										{minutesLabel(digest.audio_seconds)}
									</span>
								)}
							</span>
						</Link>
					</li>
				);
			})}
		</ul>
	);
}

/** The digest being written, at the top of the list until it's done. */
function WritingRow({
	choice,
	isCurrent,
}: {
	choice: FormChoice;
	isCurrent: boolean;
}) {
	return (
		<li className={list.row}>
			<Link href="/digests" isCurrent={isCurrent} className={list.link}>
				<span className={list.title} dir="auto">
					{scopeLabel(useScope(choice))}
				</span>
				<span className={list.meta}>{t("digests.writingRow")}</span>
			</Link>
		</li>
	);
}

function DigestForm({
	source,
	run,
	onWrite,
	onStop,
	onCancel,
}: {
	source: number | null;
	run: StreamRun | null;
	onWrite: Write;
	onStop: () => void;
	onCancel: () => void;
}) {
	const { locale } = useLocale();
	const listed = useSources().data;
	const sources = listed ?? [];
	const [picked, setChoice] = useState<FormChoice>(() =>
		source === null ? storedChoice() : { ...storedChoice(), source },
	);
	// A source deleted since it was picked, or an unknown one in the URL,
	// falls back to the Stream.
	const choice =
		listed && !listed.some((s) => s.id === picked.source)
			? { ...picked, source: null }
			: picked;
	const estimate = useEstimate(choice);
	const isStreaming = run?.status === "streaming";
	const [asking, setAsking] = useState<SummarySize | null>(null);
	// Back to Write digest once the button that had the focus is gone.
	const actions = useRef<HTMLDivElement>(null);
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
	return (
		<>
			<Select
				label={t("digests.from")}
				options={[
					{ id: ALL, label: t("digests.stream") },
					...sources.map((s) => ({ id: String(s.id), label: sourceName(s) })),
				]}
				value={choice.source === null ? ALL : String(choice.source)}
				onChange={(id) =>
					change({ ...choice, source: id === ALL ? null : Number(id) })
				}
			/>
			<Select
				label={t("digests.days")}
				options={DAYS.map((days) => ({
					id: String(days),
					label: plural("digests.dayCount", days),
				}))}
				value={String(choice.days)}
				onChange={(id) => change({ ...choice, days: Number(id) })}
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
					[
						plural("digests.articles", found.articles),
						plural("digests.stories", found.stories),
						found.headlines > 0 && plural("digests.headlines", found.headlines),
						found.left_out > 0 && plural("digests.leftOut", found.left_out),
					]
						.filter(Boolean)
						.join(" · ")
				) : null}
			</p>
			{asking ? (
				<>
					<p>{t("digests.big", { size: sizeLabel(asking, locale) })}</p>
					<DialogActions>
						<Button onPress={cancel}>{t("digests.cancel")}</Button>
						<Button variant="primary" autoFocus onPress={() => write(true)}>
							{t("digests.writeAnyway")}
						</Button>
					</DialogActions>
				</>
			) : (
				<div className={styles.dialogActions} ref={actions}>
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
					>
						{found?.cost != null
							? t("digests.writeCost", { cost: formatUsd(found.cost, locale) })
							: t("digests.write")}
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

function meta(digest: DigestRow, timeZone: string, locale: string): string {
	return `${formatDate(digest.created_at, timeZone, locale)} · ${plural(
		"digests.articles.covered",
		digest.articles,
	)}`;
}

function DigestView({ id }: { id: number }) {
	const queryClient = useQueryClient();
	const { locale } = useLocale();
	const timeZone = useStatus().data?.time_zone ?? "UTC";
	const digest = useDigest(id);
	const playing = usePlaying();
	const isPhone = useMediaQuery("(width < 768px)");
	const [isDeleting, setDeleting] = useState(false);
	// Once the pressed Mark these as read is gone, ⋯ takes the focus.
	const more = useRef<HTMLButtonElement>(null);
	const marked = (ids: readonly number[], read: boolean) => {
		patchItems(queryClient, ids, { read });
		// At once, so that the button can't be pressed again meanwhile.
		if (read)
			queryClient.setQueryData<Digest>(
				digestKey(id),
				(old) => old && { ...old, unread: 0 },
			);
		void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
		void queryClient.invalidateQueries({ queryKey: DIGESTS_KEY });
	};
	const failed = (message: string) => (error: unknown) => {
		if (!isNetworkError(error)) showToast(message);
	};
	const undo = useMutation({
		mutationFn: (ids: number[]) =>
			api("post", "/api/items/mark-unread", { body: { ids } }),
		networkMode: "always",
		onSuccess: ({ ids }) => marked(ids, false),
		onError: failed(t("list.markAll.undoFailed")),
	});
	const markRead = useMutation({
		mutationFn: () =>
			api("post", "/api/digests/{digest_id}/mark-read", {
				path: { digest_id: id },
			}),
		networkMode: "always",
		onSuccess: ({ ids }) => {
			marked(ids, true);
			more.current?.focus();
			if (ids.length === 0) return showToast(t("list.markAll.none"));
			showToast(plural("list.markAll.done", ids.length), {
				onUndo: () => undo.mutate(ids),
			});
		},
		onError: failed(t("list.markAll.failed")),
	});
	const remove = useMutation({
		mutationFn: () =>
			api("delete", "/api/digests/{digest_id}", { path: { digest_id: id } }),
		networkMode: "always",
		onSuccess: () => {
			stopWatching(id);
			// Its audio is gone, and a new digest may take its id: its position
			// mustn't carry over.
			if (playing?.kind === "digest" && playing.id === id) closePlayer();
			clearPosition(id);
			queryClient.removeQueries({ queryKey: digestKey(id) });
			void queryClient.invalidateQueries({ queryKey: DIGESTS_KEY });
			void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
			showToast(t("digests.deleted"));
			goBack(HOME);
		},
		onError: failed(t("digests.deleteFailed")),
	});

	const data = digest.data;
	// Coming back from an article opened from the digest returns to the place
	// it was scrolled to (product §8), kept when a link in it is followed.
	// The reader pane, which holds the article, scrolls it.
	const article = useRef<HTMLElement>(null);
	const hasText = !!data;
	useLayoutEffect(() => {
		if (hasText)
			article.current?.parentElement?.scrollTo({ top: keptScroll() });
	}, [hasText]);
	const unread = data?.unread ?? 0;
	const markLabel = plural("digests.markRead", unread);
	return (
		<>
			<Toolbar label={t("reader.toolbar")} className={reader.toolbar}>
				{isPhone && (
					<IconButton
						label={t("digests.all")}
						icon={<ArrowLeftIcon />}
						onPress={() => goBack(HOME)}
					/>
				)}
				{data && canListen() && (
					<IconButton
						label={t("listen.start")}
						icon={<HeadphonesIcon />}
						onPress={() =>
							listenTo({
								key: `digest-${data.id}`,
								title: scopeLabel(data),
								href: `/digests/${data.id}`,
							})
						}
					/>
				)}
				{unread > 0 && (
					<IconButton
						label={markLabel}
						icon={<CheckCheckIcon />}
						isDisabled={markRead.isPending}
						onPress={() => markRead.mutate()}
					/>
				)}
				<span className={styles.grow} />
				<MenuTrigger>
					<IconButton
						ref={more}
						label={t("reader.more")}
						icon={<EllipsisIcon />}
						isDisabled={!data}
					/>
					<Menu onAction={() => setDeleting(true)}>
						<MenuItem id="delete">{t("digests.delete")}</MenuItem>
					</Menu>
				</MenuTrigger>
			</Toolbar>
			{digest.isError && (
				<p role="alert" className={`${reader.content} ${reader.empty}`}>
					{digest.error.message}
				</p>
			)}
			{data && (
				<article
					ref={article}
					className={reader.article}
					aria-label={scopeLabel(data)}
					onClickCapture={(event) => {
						if (event.target instanceof Element && event.target.closest("a"))
							keepScroll(event.currentTarget.parentElement?.scrollTop ?? 0);
					}}
				>
					<h2 className={styles.title}>{scopeLabel(data)}</h2>
					<p className={styles.meta}>{meta(data, timeZone, locale)}</p>
					<DigestAudio digest={data} />
					<DigestText digest={data} listen={`digest-${data.id}`} />
					{unread > 0 && (
						<div className={styles.actions}>
							<Button
								variant="primary"
								isDisabled={markRead.isPending}
								onPress={() => markRead.mutate()}
							>
								{markLabel}
							</Button>
						</div>
					)}
				</article>
			)}
			<Dialog
				title={t("digests.deleteTitle")}
				role="alertdialog"
				isOpen={isDeleting}
				onOpenChange={setDeleting}
			>
				{(close) => (
					<>
						<p>{t("digests.deleteText")}</p>
						<DialogActions>
							<Button onPress={close}>{t("digests.cancel")}</Button>
							<Button
								variant="primary"
								autoFocus
								onPress={() => {
									close();
									remove.mutate();
								}}
							>
								{t("digests.delete")}
							</Button>
						</DialogActions>
					</>
				)}
			</Dialog>
		</>
	);
}
