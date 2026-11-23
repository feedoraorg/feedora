import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { useLocale } from "react-aria-components";
import { goBack, navigate } from "../../app/router";
import { ApiError, api } from "../../lib/api";
import type { Digest, DigestRow } from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";
import { useMediaQuery } from "../../lib/media";
import { formatDate } from "../../lib/time";
import { useChatStream } from "../../lib/useChatStream";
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
};

export function DigestsPage({
	id,
	source,
	header,
	listClassName,
	readerClassName,
}: DigestsPageProps) {
	const [isNew, setNew] = useState(source !== null);
	const open = (isOpen: boolean) => {
		setNew(isOpen);
		// The source's pick is spent once the dialog closes.
		if (!isOpen && source !== null) navigate(HOME, { replace: true });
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
			<section className={listClassName} aria-label={t("view.digests")}>
				{header(controls)}
				<DigestList id={id} />
			</section>
			<section className={readerClassName} aria-label={t("digests.pane")}>
				{id === null ? (
					<>
						<div className={reader.toolbar} />
						<p className={`${reader.content} ${reader.empty}`}>
							{t("digests.select")}
						</p>
					</>
				) : (
					<DigestView key={id} id={id} />
				)}
			</section>
			<Dialog title={t("digests.new")} isOpen={isNew} onOpenChange={open}>
				{(close) => (
					<DigestForm source={source} onWritten={close} onCancel={close} />
				)}
			</Dialog>
		</>
	);
}

function DigestList({ id }: { id: number | null }) {
	const digests = useDigests();
	const { locale } = useLocale();
	const timeZone = useStatus().data?.time_zone ?? "UTC";
	if (digests.isError)
		return <p className={list.empty}>{digests.error.message}</p>;
	if (!digests.data) return null;
	if (digests.data.length === 0)
		return <p className={list.empty}>{t("digests.empty")}</p>;
	return (
		<ul className={list.items}>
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

function DigestForm({
	source,
	onWritten,
	onCancel,
}: {
	source: number | null;
	onWritten: () => void;
	onCancel: () => void;
}) {
	const queryClient = useQueryClient();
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
	const stream = useChatStream();
	const [asking, setAsking] = useState<SummarySize | null>(null);
	// Back to Write digest once the button that had the focus is gone.
	const actions = useRef<HTMLDivElement>(null);
	const [refocus, setRefocus] = useState(false);
	useEffect(() => {
		if (!refocus || stream.isStreaming) return;
		setRefocus(false);
		actions.current
			?.querySelector<HTMLButtonElement>("button:last-child")
			?.focus();
	}, [refocus, stream.isStreaming]);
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
		stream.stop();
		setRefocus(true);
	};
	const write = (confirmed: boolean) => {
		setAsking(null);
		stream.start("/api/digests", {
			body: { ...choice, confirmed },
			onConfirm: (data) => setAsking(data as SummarySize),
			onDone: (data) => {
				const { digest } = data as { digest: Digest };
				queryClient.setQueryData(digestKey(digest.id), digest);
				void queryClient.invalidateQueries({ queryKey: DIGESTS_KEY });
				onWritten();
				navigate({ view: "digests", id: digest.id, source: null });
			},
		});
	};
	const found = estimate.data;
	const run = stream.run;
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
					{stream.isStreaming ? (
						<Button autoFocus onPress={stop}>
							{t("digests.stop")}
						</Button>
					) : (
						<Button onPress={onCancel}>{t("digests.cancel")}</Button>
					)}
					<Button
						variant="primary"
						isDisabled={!found?.stories || stream.isStreaming}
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
			{run?.status === "streaming" && (
				<RenderedMarkdown
					className={styles.text}
					markdown={run.text || t("digests.writing")}
					url=""
					lang={undefined}
					isStreaming
				/>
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
	const items = useMemo(() => new Set(digest.data?.items), [digest.data]);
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
			showToast(t("digests.deleted"));
			goBack(HOME);
		},
		onError: failed(t("digests.deleteFailed")),
	});

	const data = digest.data;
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
				<article className={reader.article} aria-label={scopeLabel(data)}>
					<h2 className={styles.title}>{scopeLabel(data)}</h2>
					<p className={styles.meta}>{meta(data, timeZone, locale)}</p>
					<DigestAudio digest={data} />
					<RenderedMarkdown
						listen={`digest-${data.id}`}
						className={styles.text}
						markdown={data.text}
						url=""
						lang={data.lang}
						items={items}
					/>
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
