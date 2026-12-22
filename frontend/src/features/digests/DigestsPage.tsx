import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
	type ReactNode,
	type RefObject,
	useCallback,
	useEffect,
	useId,
	useLayoutEffect,
	useRef,
	useState,
} from "react";
import { useLocale } from "react-aria-components";
import { flushSync } from "react-dom";
import type { FocusMode } from "../../app/focusMode";
import { type ReaderPhase, useKept } from "../../app/readerPhase";
import { goBack, keepScroll, keptScroll, navigate } from "../../app/router";
import { ApiError, api } from "../../lib/api";
import type { Digest, DigestRow } from "../../lib/apiTypes";
import { IS_DEMO } from "../../lib/demo";
import { plural, t } from "../../lib/i18n";
import { useMediaQuery } from "../../lib/media";
import { ShortcutsOff, useEscape } from "../../lib/shortcuts";
import { formatDate } from "../../lib/time";
import type { StreamRun } from "../../lib/useChatStream";
import { Bar } from "../../ui/Bar";
import { Button } from "../../ui/Button";
import { Dialog, DialogActions } from "../../ui/Dialog";
import { IconButton } from "../../ui/IconButton";
import {
	BasketIcon,
	CheckCheckIcon,
	EllipsisIcon,
	HeadphonesIcon,
	PlusIcon,
} from "../../ui/icons/icons";
import { Link } from "../../ui/Link";
import { Menu, MenuItem, MenuTrigger } from "../../ui/Menu";
import { Select } from "../../ui/Select";
import { showToast } from "../../ui/toasts";
import { formatUsd } from "../ai/usage";
import { useCategories } from "../categories/categories";
import list from "../list/ItemList.module.css";
import { patchItems } from "../list/items";
import { canListen, listenTo } from "../listen/start";
import { closePlayer, usePlaying } from "../player/player";
import { clearPosition } from "../player/position";
import { BackButton } from "../reader/BackButton";
import { BarMiddle, FocusButton, UnreadLeft } from "../reader/BarMiddle";
import reader from "../reader/Reader.module.css";
import { RenderedMarkdown } from "../reader/RenderedMarkdown";
import { useSavedSearches } from "../search/savedSearches";
import type { PageHeader } from "../settings/SettingsPage";
import { sourceName } from "../sources/sources";
import { useSources } from "../sources/useSources";
import { isNetworkError, STATUS_KEY } from "../status/status";
import { useStatus } from "../status/useStatus";
import { SetupLinks, useModelShown } from "../summary/SummaryCard";
import { sizeLabel } from "../summary/summary";
import type { SummarySize } from "../summary/useSummarize";
import { useTopics } from "../topics/topics";
import { minutesLabel, stopWatching } from "./audio";
import { coverage } from "./coverage";
import { DigestAudio } from "./DigestAudio";
import styles from "./Digests.module.css";
import { DigestText } from "./DigestText";
import {
	answerNewDigest,
	DIGESTS_KEY,
	digestKey,
	type FormChoice,
	newDigestAsked,
	PICKED,
	STREAM,
	scopeLabel,
	storeChoice,
	storedChoice,
	streamChoiceLabel,
	TODAY,
	useDigest,
	useDigests,
	useEstimate,
} from "./digests";
import { PickingView } from "./PickingView";
import { streamed } from "./sections";
import {
	clearFailedWriting,
	setWritingPage,
	stopWriting,
	useWriting,
	writeDigest,
} from "./writing";

// For the app's lazy import (Shell.tsx).
export { PlayerBar } from "../player/PlayerBar";
// The Shell follows a digest the server writes from this chunk, whose
// writing module it is: one of its own added 1.8 kB to the initial JS.
export { joinWriting } from "./writing";

const HOME = { view: "digests", id: null } as const;
const backToDigests = () => goBack(HOME);

/** Back to the digests puts the focus on the digest just read, unless it
    went somewhere on purpose, as `ItemList` does for an article. */
function useBackToDigest(
	open: number | null,
	pane: RefObject<HTMLElement | null>,
) {
	const closing = useRef(open);
	useEffect(() => {
		const closed = closing.current;
		closing.current = open;
		if (open !== null || closed === null) return;
		const active = document.activeElement;
		const isLost =
			!active ||
			active === document.body ||
			!active.checkVisibility() ||
			active.closest("[data-pane=reader]") !== null;
		if (!isLost) return;
		pane.current
			?.querySelector<HTMLElement>(`a[href="/digests/${closed}"]`)
			?.focus({ preventScroll: true });
	}, [open, pane]);
}
const REPLACE = { replace: true };

/** Digests (product §8), laid out as the Stream: the list of digests and
    the open one, `id`. New digest opens the dialog that writes one. */
export type DigestsPageProps = {
	id: number | null;
	/** Pick articles… shows (/digests/pick), New digest kept for Back. */
	isPicking?: boolean;
	header: PageHeader;
	/** Back to the top, for the list and the open digest, from the shell,
	    which keeps its controls out of this chunk's share of the libraries
	    (vite.config.ts). */
	backToTop: ReactNode;
	listClassName?: string;
	readerClassName?: string;
	/** The frame around the open digest (Shell.module.css). */
	frameClassName?: string;
	/** Closing, the reader keeps the digest it had, out of reach. */
	phase?: ReaderPhase;
	/** Whether a digest is being written into the reader pane, which a phone
	    then shows. */
	onWriting?: (isWriting: boolean) => void;
	/** Focus, while a digest is open on a wide screen (product §5). */
	focus?: FocusMode | null;
};

export function DigestsPage({
	id,
	isPicking = false,
	header,
	backToTop,
	listClassName,
	readerClassName,
	frameClassName,
	phase = "closed",
	onWriting,
	focus = null,
}: DigestsPageProps) {
	const shownId = useKept(id, phase);
	// Write digest in Picked's header opens it at once.
	const [isNew, setNew] = useState(newDigestAsked);
	useEffect(answerNewDigest, []);
	// Pick articles… from New digest opens it again on Done or Back, Picked
	// chosen; from elsewhere, Done opens it too.
	const reopen = useRef(false);
	const fromForm = useRef(false);
	const leaving = useRef(false);
	useEffect(() => {
		leaving.current = false;
		if (isPicking || !reopen.current) return;
		reopen.current = false;
		fromForm.current = false;
		setNew(true);
	}, [isPicking]);
	const pickArticles = () => {
		storeChoice(PICKED);
		reopen.current = true;
		fromForm.current = true;
		navigate({ view: "pick" });
	};
	// Cancel leaves as Done does, with From as it was.
	const donePicking = (isCancelled = false) => {
		// Once: a second Done before Back lands would go back past it.
		if (leaving.current) return;
		leaving.current = true;
		if (!isCancelled) storeChoice(PICKED);
		reopen.current = true;
		if (fromForm.current) goBack(HOME);
		else navigate(HOME, REPLACE);
	};
	const choices = useChoices();

	// The digest being written: the dialog's until its text starts, then the
	// list's Writing… row and the reader pane's (product §8). It goes on
	// while another view is open.
	const stream = useWriting();
	const writing = stream.writing;
	const shown = useRef(id);
	shown.current = id;
	const picking = useRef(isPicking);
	picking.current = isPicking;
	const toDigest = (digestId: number | null) => {
		if (digestId !== null) navigate({ view: "digests", id: digestId });
		else if (shown.current !== null) navigate(HOME);
	};
	const listPane = useRef<HTMLElement>(null);
	const readerPane = useRef<HTMLElement>(null);
	const run = stream.run;
	useEffect(() => {
		setWritingPage({
			onText: () => {
				setNew(false);
				toDigest(null);
			},
			onDone: (digest) => {
				setNew(false);
				// Not away from Pick articles…, where the user went on.
				if (shown.current === null && !picking.current) toDigest(digest.id);
			},
		});
		return () => setWritingPage(null);
	});
	// Another digest opened: a failed writing is left behind.
	useEffect(() => {
		if (id !== null && !stream.isStreaming) clearFailedWriting();
	}, [id, stream.isStreaming]);
	// Back on a phone shows the list while the digest is written; its
	// Writing… row shows it again, and so does the next digest written.
	// Each piece of text makes a new run, so only a start counts.
	const [isWritingHidden, setWritingHidden] = useState(false);
	const hideWriting = useCallback(() => setWritingHidden(true), []);
	const isRunning = run !== null;
	useEffect(() => {
		if (isRunning) setWritingHidden(false);
	}, [isRunning]);
	const isWritingShown = writing !== null && !isWritingHidden;
	// Before the paint, so that a phone shows the right pane at once.
	useLayoutEffect(
		() => onWriting?.(isWritingShown),
		[isWritingShown, onWriting],
	);
	// Its pane gone, the focus goes to the list's first digest, which a
	// phone shows again at once.
	const stop = () => {
		flushSync(() => {
			stopWriting();
			onWriting?.(false);
		});
		// Not Picked articles, above the digests.
		listPane.current
			?.querySelector<HTMLElement>(`.${list.link}:not(.${styles.basket})`)
			?.focus();
	};

	useBackToDigest(id, listPane);

	// As a list header's controls: an icon button (product §5).
	const controls = (
		<IconButton
			label={t("digests.new")}
			icon={<PlusIcon />}
			isDisabled={IS_DEMO}
			onPress={() => setNew(true)}
		/>
	);
	if (isPicking)
		return (
			<PickingView
				header={header}
				groups={choices.groups}
				onDone={() => donePicking()}
				onCancel={() => donePicking(true)}
			/>
		);
	return (
		<>
			<section
				ref={listPane}
				className={listClassName}
				aria-label={t("view.digests")}
			>
				{header(controls)}
				<DigestList
					id={id}
					writing={stream.isStreaming ? writing : null}
					onShowWriting={() => setWritingHidden(false)}
				/>
				{backToTop}
			</section>
			<section
				ref={readerPane}
				className={`${readerClassName ?? ""} ${reader.pane}`}
				aria-label={t("digests.pane")}
				data-pane="reader"
			>
				<ShortcutsOff value={phase === "closing"}>
					<div className={frameClassName} inert={phase === "closing"}>
						{shownId !== null ? (
							<DigestView
								key={shownId}
								id={shownId}
								pane={readerPane}
								focus={focus}
							/>
						) : writing && run ? (
							<WritingView
								choice={writing}
								run={run}
								pane={readerPane}
								focus={focus}
								onBack={hideWriting}
								onStop={stop}
							/>
						) : null}
					</div>
				</ShortcutsOff>
				{/* The pane's, which it scrolls, out of the frame. */}
				{shownId !== null && backToTop}
			</section>
			<Dialog title={t("digests.new")} isOpen={isNew} onOpenChange={setNew}>
				{(close) => (
					<DigestForm
						// Its failure, until the text starts; then the reader pane's.
						run={writing ? null : run}
						onWrite={writeDigest}
						onStop={stopWriting}
						onCancel={close}
						onPickArticles={pickArticles}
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

/** The From choices, in the sidebar's order and under its headings
    (product §8), each with its name. */
function useChoices() {
	const saved = useSavedSearches().data;
	const topics = useTopics().data;
	const sources = useSources().data;
	const categories = useCategories().data;
	const groups = [
		{
			view: "saved",
			label: t("sidebar.savedSearches"),
			names: saved?.map((s) => [s.id, s.name] as const),
		},
		{
			view: "topic",
			label: t("sidebar.topics"),
			names: topics?.map((s) => [s.id, s.name] as const),
		},
		{
			view: "category",
			label: t("digests.categories"),
			names: categories?.map((c) => [c.id, c.name] as const),
		},
		{
			view: "source",
			label: t("sidebar.sources"),
			names: sources?.map((s) => [s.id, sourceName(s)] as const),
		},
	] as const;
	return {
		groups: groups.map(({ view, label, names = [] }) => ({
			id: `${view}s`,
			label,
			view,
			options: names.map(([id, name]) => ({
				id: `${view}:${id}`,
				label: name,
			})),
		})),
		// Whether each group has loaded, so a gone choice can be told apart.
		isLoaded: (view: FormChoice["view"]) =>
			view === "stream" ||
			view === "today" ||
			groups.some((g) => g.view === view && g.names),
	};
}

function choiceKey({ view, id }: FormChoice): string {
	return id === null ? view : `${view}:${id}`;
}

function choiceOf(key: string): FormChoice {
	const [view, id] = key.split(":");
	if (id === undefined)
		return view === "picked" ? PICKED : view === "today" ? TODAY : STREAM;
	return { view: view as FormChoice["view"], id: Number(id) };
}

/** The scope a digest being written covers, named as its row will be. */
function useScope(choice: FormChoice): Pick<DigestRow, "scope"> {
	const key = choiceKey(choice);
	const name =
		useChoices()
			.groups.flatMap((g) => g.options)
			.find((o) => o.id === key)?.label ?? "";
	return { scope: { view: choice.view, id: choice.id, name } };
}

/** The digest being written, its text as it comes, and Stop; or why it
    failed. Its bar starts as an open digest's: Back on a phone, which shows
    the list while it is written, or Focus. */
function WritingView({
	choice,
	run,
	pane,
	focus,
	onBack,
	onStop,
}: {
	choice: FormChoice;
	run: StreamRun;
	pane: RefObject<HTMLElement | null>;
	focus: FocusMode | null;
	onBack: () => void;
	onStop: () => void;
}) {
	const scope = useScope(choice);
	const isPhone = useMediaQuery("(width < 768px)");
	useEscape(focus?.isFocused ? null : onBack);
	return (
		<>
			<Bar
				label={t("reader.toolbar")}
				className={isPhone ? undefined : reader.paneToolbar}
			>
				<BackButton label={t("digests.all")} onBack={onBack} />
				{focus && <FocusButton focus={focus} />}
				<BarMiddle left={null} title={scopeLabel(scope)} pane={pane} />
				{run.status === "streaming" && (
					<span className={reader.toolbarEnd}>
						<Button onPress={onStop}>{t("digests.stop")}</Button>
					</span>
				)}
			</Bar>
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
	onShowWriting,
}: {
	id: number | null;
	writing: FormChoice | null;
	onShowWriting: () => void;
}) {
	const digests = useDigests();
	const { locale } = useLocale();
	const status = useStatus().data;
	const timeZone = status?.time_zone ?? "UTC";
	const picks = status?.picked ?? 0;
	// Picked articles shows before the digests load, or if they fail.
	return (
		<>
			<ul className={list.items}>
				{/* Picked, the articles for the next digest, always first
			    (product §8). */}
				<li className={list.row}>
					<Link href="/picked" className={`${list.link} ${styles.basket}`}>
						<span className={list.title}>
							<BasketIcon />
							{t("digests.basket")}
						</span>
						<span className={list.meta}>
							{picks
								? plural("digests.basket.picks", picks)
								: t("digests.basket.empty")}
						</span>
					</Link>
				</li>
				{writing && (
					<WritingRow
						choice={writing}
						isCurrent={id === null}
						onPress={onShowWriting}
					/>
				)}
				{digests.data?.map((digest) => {
					const read = digest.unread === 0;
					return (
						<li key={digest.id} className={list.row}>
							<Link
								href={`/digests/${digest.id}`}
								// Another digest takes the open one's place: Back returns to
								// the list (product.md, Back).
								routerOptions={id === null ? undefined : REPLACE}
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
			{digests.isError ? (
				<p className={list.empty}>{digests.error.message}</p>
			) : (
				digests.data?.length === 0 &&
				!writing && <p className={list.empty}>{t("digests.empty")}</p>
			)}
		</>
	);
}

/** The digest being written, at the top of the list until it's done. */
function WritingRow({
	choice,
	isCurrent,
	onPress,
}: {
	choice: FormChoice;
	isCurrent: boolean;
	onPress: () => void;
}) {
	return (
		<li className={list.row}>
			<Link
				href="/digests"
				isCurrent={isCurrent}
				className={list.link}
				onPress={onPress}
			>
				<span className={list.title} dir="auto">
					{scopeLabel(useScope(choice))}
				</span>
				<span className={list.meta}>{t("digests.writingRow")}</span>
			</Link>
		</li>
	);
}

function DigestForm({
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

function meta(digest: DigestRow, timeZone: string, locale: string): string {
	return `${formatDate(digest.created_at, timeZone, locale)} · ${plural(
		"digests.articles.covered",
		digest.articles,
	)}`;
}

/** An open digest, its bar laid out as the article reader's (product §5,
    Bars): Back, Focus, the title area ("12 left", then the digest's
    title), Mark these N as read, Listen and ⋯. */
function DigestView({
	id,
	pane,
	focus,
}: {
	id: number;
	pane: RefObject<HTMLElement | null>;
	focus: FocusMode | null;
}) {
	const queryClient = useQueryClient();
	const { locale } = useLocale();
	const timeZone = useStatus().data?.time_zone ?? "UTC";
	const digest = useDigest(id);
	const playing = usePlaying();
	const isPhone = useMediaQuery("(width < 768px)");
	const [isModelShown] = useModelShown();
	// Esc closes the digest at every width, after Focus (product §5, Layout).
	useEscape(focus?.isFocused ? null : backToDigests);
	const [isDeleting, setDeleting] = useState(false);
	// Once the pressed Mark these as read is gone, ⋯ takes the focus.
	const more = useRef<HTMLButtonElement>(null);
	const marked = (ids: readonly number[], read: boolean, isAll = read) => {
		patchItems(queryClient, ids, { read });
		// At once, so that the buttons can't be pressed again meanwhile.
		const changed = new Set(ids);
		queryClient.setQueryData<Digest>(
			digestKey(id),
			(old) =>
				old && {
					...old,
					stories: old.stories.map((row) =>
						changed.has(row.id) ? { ...row, read } : row,
					),
					...(isAll && { unread: 0 }),
				},
		);
		if (!isAll) void queryClient.invalidateQueries({ queryKey: digestKey(id) });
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
		// One theme's stories, or all.
		mutationFn: (theme?: number) =>
			api("post", "/api/digests/{digest_id}/mark-read", {
				path: { digest_id: id },
				query: { theme },
			}),
		networkMode: "always",
		onSuccess: ({ ids }, theme) => {
			marked(ids, true, theme === undefined);
			if (theme === undefined) more.current?.focus();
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
			for (const { number } of digest.data?.episodes ?? [])
				clearPosition({ kind: "digest", id, part: number });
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
	// Found from the article: the pane's ref is set after this effect runs.
	const article = useRef<HTMLElement>(null);
	const hasText = !!data;
	useLayoutEffect(() => {
		if (hasText)
			article.current
				?.closest("[data-pane=reader]")
				?.scrollTo({ top: keptScroll() });
	}, [hasText]);
	const unread = data?.unread ?? 0;
	const markLabel = plural("digests.markRead", unread);
	const title = data ? scopeLabel(data) : "";
	return (
		<>
			<Bar
				label={t("reader.toolbar")}
				className={isPhone ? undefined : reader.paneToolbar}
			>
				<BackButton label={t("digests.all")} onBack={backToDigests} />
				{focus && <FocusButton focus={focus} />}
				<BarMiddle
					left={data && <UnreadLeft left={unread} view={title} />}
					title={title}
					pane={pane}
				/>
				{unread > 0 && (
					<span className={reader.group}>
						<IconButton
							label={markLabel}
							icon={<CheckCheckIcon />}
							isDisabled={IS_DEMO || markRead.isPending}
							onPress={() => markRead.mutate(undefined)}
						/>
					</span>
				)}
				{data && canListen() && (
					<span className={reader.group}>
						<IconButton
							label={t("listen.start")}
							icon={<HeadphonesIcon />}
							onPress={() =>
								listenTo({
									key: `digest-${data.id}`,
									title,
									href: `/digests/${data.id}`,
								})
							}
						/>
					</span>
				)}
				<span className={reader.toolbarEnd}>
					<MenuTrigger>
						<IconButton
							ref={more}
							label={t("reader.more")}
							icon={<EllipsisIcon />}
							isDisabled={!data}
						/>
						<Menu onAction={() => setDeleting(true)}>
							<MenuItem id="delete" isDisabled={IS_DEMO}>
								{t("digests.delete")}
							</MenuItem>
						</Menu>
					</MenuTrigger>
				</span>
			</Bar>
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
							keepScroll(pane.current?.scrollTop ?? 0);
					}}
				>
					<h2 className={styles.title} tabIndex={-1}>
						{scopeLabel(data)}
					</h2>
					<DigestText
						digest={data}
						listen={`digest-${data.id}`}
						note={
							<>
								{meta(data, timeZone, locale)}
								{isModelShown && (
									<>
										{" · "}
										<span dir="auto">{data.model}</span>
										{" · "}
										<Link href="/settings#models" className={styles.noteLink}>
											{t("summary.changeModel")}
										</Link>
									</>
								)}
							</>
						}
						audio={<DigestAudio digest={data} />}
						onMarkTheme={(theme) => markRead.mutate(theme.number)}
					/>
					{unread > 0 && (
						<div className={styles.actions}>
							<Button
								variant="primary"
								isDisabled={IS_DEMO || markRead.isPending}
								onPress={() => markRead.mutate(undefined)}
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
