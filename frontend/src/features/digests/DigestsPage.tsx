import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { useLocale } from "react-aria-components";
import { goBack, navigate } from "../../app/router";
import { ApiError, api } from "../../lib/api";
import type { Digest, DigestRow } from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";
import { formatDate } from "../../lib/time";
import { useChatStream } from "../../lib/useChatStream";
import { Button } from "../../ui/Button";
import { Dialog, DialogActions } from "../../ui/Dialog";
import { IconButton } from "../../ui/IconButton";
import { ArrowLeftIcon } from "../../ui/icons/icons";
import { Link } from "../../ui/Link";
import { Select } from "../../ui/Select";
import { showToast } from "../../ui/toasts";
import { formatUsd } from "../ai/usage";
import { patchItems } from "../list/items";
import { ListenButton } from "../listen/ListenButton";
import { closePlayer, usePlaying } from "../player/player";
import { clearPosition } from "../player/position";
import { RenderedMarkdown } from "../reader/RenderedMarkdown";
import type { PageHeader } from "../settings/SettingsPage";
import { sourceName } from "../sources/sources";
import { useSources } from "../sources/useSources";
import { isNetworkError, STATUS_KEY } from "../status/status";
import { useStatus } from "../status/useStatus";
import { SetupLinks } from "../summary/SummaryCard";
import { sizeLabel } from "../summary/summary";
import type { SummarySize } from "../summary/useSummarize";
import { stopWatching } from "./audio";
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

/** Digests (product §8): the form that writes one, and the past ones; or
    digest `id`. `source`, from a source's menu, is the form's pick. */
export function DigestsPage({
	id,
	source,
	header,
}: {
	id: number | null;
	source: number | null;
	header: PageHeader;
}) {
	if (id !== null) return <DigestView key={id} id={id} header={header} />;
	return (
		<>
			{header()}
			<div className={styles.body}>
				<DigestForm key={source} source={source} />
				<PastDigests />
			</div>
		</>
	);
}

function DigestForm({ source }: { source: number | null }) {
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
		actions.current?.querySelector("button")?.focus();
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
				navigate({ view: "digests", id: digest.id, source: null });
			},
		});
	};
	const found = estimate.data;
	const run = stream.run;
	return (
		<section className={styles.card} aria-label={t("digests.form")}>
			<div className={styles.fields}>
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
			</div>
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
				<div className={styles.actions}>
					<p>{t("digests.big", { size: sizeLabel(asking, locale) })}</p>
					<Button variant="primary" autoFocus onPress={() => write(true)}>
						{t("digests.writeAnyway")}
					</Button>
					<Button onPress={cancel}>{t("digests.cancel")}</Button>
				</div>
			) : (
				<div className={styles.actions} ref={actions}>
					<Button
						variant="primary"
						isDisabled={!found?.stories || stream.isStreaming}
						onPress={() => write(false)}
					>
						{found?.cost != null
							? t("digests.writeCost", { cost: formatUsd(found.cost, locale) })
							: t("digests.write")}
					</Button>
					{stream.isStreaming && (
						<Button autoFocus onPress={stop}>
							{t("digests.stop")}
						</Button>
					)}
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
		</section>
	);
}

function PastDigests() {
	const digests = useDigests();
	const { locale } = useLocale();
	const timeZone = useStatus().data?.time_zone ?? "UTC";
	if (digests.isError)
		return <p className={styles.failed}>{digests.error.message}</p>;
	if (!digests.data) return null;
	return (
		<section aria-labelledby="past-digests">
			<h2 id="past-digests" className={styles.heading}>
				{t("digests.past")}
			</h2>
			{digests.data.length === 0 ? (
				<p className={styles.muted}>{t("digests.empty")}</p>
			) : (
				<ul className={styles.list}>
					{digests.data.map((digest) => (
						<li key={digest.id} className={styles.row}>
							<Link href={`/digests/${digest.id}`} className={styles.name}>
								{scopeLabel(digest)}
							</Link>
							<span className={styles.muted}>
								{meta(digest, timeZone, locale)}
							</span>
						</li>
					))}
				</ul>
			)}
		</section>
	);
}

function meta(digest: DigestRow, timeZone: string, locale: string): string {
	return `${formatDate(digest.created_at, timeZone, locale)} · ${plural(
		"digests.articles.covered",
		digest.articles,
	)}`;
}

function DigestView({ id, header }: { id: number; header: PageHeader }) {
	const queryClient = useQueryClient();
	const { locale } = useLocale();
	const timeZone = useStatus().data?.time_zone ?? "UTC";
	const digest = useDigest(id);
	const playing = usePlaying();
	const [isDeleting, setDeleting] = useState(false);
	const items = useMemo(() => new Set(digest.data?.items), [digest.data]);
	const home = { view: "digests", id: null, source: null } as const;

	const top = useRef<HTMLDivElement>(null);
	const actions = useRef<HTMLDivElement>(null);
	// Once the pressed Mark these as read is gone, the next button where it
	// was takes the focus: Listen at the top, Delete at the end.
	const [refocus, setRefocus] = useState<"top" | "end" | null>(null);
	const unread = digest.data?.unread;
	useEffect(() => {
		if (!refocus || unread !== 0) return;
		setRefocus(null);
		const near = refocus === "top" ? top.current : null;
		(
			near?.querySelector("button") ?? actions.current?.querySelector("button")
		)?.focus();
	}, [refocus, unread]);
	const marked = (ids: readonly number[], read: boolean) => {
		patchItems(queryClient, ids, { read });
		// At once, so that the button can't be pressed again meanwhile.
		if (read)
			queryClient.setQueryData<Digest>(
				digestKey(id),
				(old) => old && { ...old, unread: 0 },
			);
		void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
		void queryClient.invalidateQueries({ queryKey: digestKey(id) });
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
		mutationFn: (_from: "top" | "end") =>
			api("post", "/api/digests/{digest_id}/mark-read", {
				path: { digest_id: id },
			}),
		networkMode: "always",
		onSuccess: ({ ids }, from) => {
			marked(ids, true);
			setRefocus(from);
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
			goBack(home);
		},
		onError: failed(t("digests.deleteFailed")),
	});

	const back = (
		<IconButton
			label={t("digests.all")}
			icon={<ArrowLeftIcon />}
			onPress={() => goBack(home)}
		/>
	);
	const data = digest.data;
	return (
		<>
			{header(undefined, back)}
			<div className={styles.body}>
				{digest.isError && (
					<p className={styles.failed}>{digest.error.message}</p>
				)}
				{data && (
					<article aria-label={scopeLabel(data)}>
						<h2 className={styles.title}>{scopeLabel(data)}</h2>
						<p className={styles.muted}>{meta(data, timeZone, locale)}</p>
						<div className={styles.actions} ref={top}>
							<ListenButton
								listenKey={`digest-${data.id}`}
								title={scopeLabel(data)}
								href={`/digests/${data.id}`}
								unavailableClassName={styles.muted}
							/>
							{data.unread > 0 && (
								<Button
									isDisabled={markRead.isPending}
									onPress={() => markRead.mutate("top")}
								>
									{plural("digests.markRead", data.unread)}
								</Button>
							)}
						</div>
						<DigestAudio digest={data} />
						<RenderedMarkdown
							listen={`digest-${data.id}`}
							className={styles.text}
							markdown={data.text}
							url=""
							lang={data.lang}
							items={items}
						/>
						<div className={styles.actions} ref={actions}>
							{data.unread > 0 && (
								<Button
									variant="primary"
									isDisabled={markRead.isPending}
									onPress={() => markRead.mutate("end")}
								>
									{plural("digests.markRead", data.unread)}
								</Button>
							)}
							<Button
								isDisabled={remove.isPending}
								onPress={() => setDeleting(true)}
							>
								{t("digests.delete")}
							</Button>
						</div>
					</article>
				)}
			</div>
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
