// SPDX-License-Identifier: AGPL-3.0-only

import {
	keepPreviousData,
	useMutation,
	useQuery,
	useQueryClient,
} from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";
import { useLocale } from "react-aria-components";
import { ApiError, api, problemMessage } from "../../lib/api";
import type { Digest, Episode } from "../../lib/apiTypes";
import { IS_DEMO } from "../../lib/demo";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Fold, FoldPanel } from "../../ui/Disclosure";
import { IconButton } from "../../ui/IconButton";
import {
	ChevronDownIcon,
	ChevronUpIcon,
	HeadphonesIcon,
} from "../../ui/icons/icons";
import { ProgressBar } from "../../ui/ProgressBar";
import { showToast } from "../../ui/toasts";
import { formatUsd } from "../ai/usage";
import { PlayIcon } from "../player/icons";
import { type Episodic, play } from "../player/player";
import { isNetworkError } from "../status/status";
import { SetupLinks } from "../summary/SummaryCard";
import { isWatched, minutesLabel, useAudioEstimate, watchAudio } from "./audio";
import styles from "./Digests.module.css";
import { digestKey, scopeLabel } from "./digests";

/** A text digest's audio (product §8), a row of its AI card: its heading
    with Play all (several episodes), then one row per episode, then Create
    all while one isn't made. */
export function DigestAudio({ digest }: { digest: Digest }) {
	const { id, episodes } = digest;
	if (!episodes.length) return null;
	const several = episodes.length > 1;
	const queue = made(digest);
	return (
		<section className={styles.audio} aria-labelledby={`audio-${id}`}>
			<div className={styles.audioHead}>
				<h3 id={`audio-${id}`} className={styles.audioTitle}>
					<HeadphonesIcon />
					{t("digests.audio.label")}
				</h3>
				{several && queue.length > 0 && (
					<Button onPress={() => playFrom(digest, 0)}>
						<PlayIcon />
						{t("digests.audio.playAll")}
					</Button>
				)}
			</div>
			<ol className={styles.episodes}>
				{episodes.map((episode) => (
					<EpisodeRow key={episode.number} digest={digest} audio={episode} />
				))}
				{several && <CreateAll key={`all-${id}`} digest={digest} />}
			</ol>
		</section>
	);
}

/** An episode's name: Overview, its theme's or Other stories. */
function episodeName(digest: Digest, episode: Episode): string {
	if (episode.kind === "overview") return t("digests.audio.overview");
	if (episode.kind === "other") return t("digests.otherStories");
	const theme = digest.themes.find((one) => one.number === episode.theme);
	return theme?.name ?? scopeLabel(digest);
}

/** Play all's episodes: those made whose file is kept, in order. */
function made(digest: Digest): Episodic[] {
	const several = digest.episodes.length > 1;
	return digest.episodes
		.filter((episode) => episode.status === "ready" && episode.file)
		.map((episode) => ({
			part: episode.number,
			title: several
				? t("digests.audio.episodeTitle", {
						digest: scopeLabel(digest),
						episode: episodeName(digest, episode),
					})
				: scopeLabel(digest),
		}));
}

/** Plays episode `number` of the digest, then the others made after it. */
function playFrom(digest: Digest, number: number) {
	const queue = made(digest);
	const start = queue.find((episode) => episode.part === number) ?? queue[0];
	if (!start) return;
	play({
		kind: "digest",
		id: digest.id,
		part: start.part,
		title: start.title,
		queue,
	});
}

/** Create all, the last row while an episode isn't made, with their total
    length and cost. */
function CreateAll({ digest }: { digest: Digest }) {
	const queryClient = useQueryClient();
	const { locale } = useLocale();
	const { id } = digest;
	const estimateId = useId();
	const left = digest.episodes
		.filter(
			(episode) =>
				episode.status === null ||
				episode.status === "failed" ||
				episode.status === "cancelled",
		)
		.map((episode) => episode.number);
	const offered = left.length > 0;
	const estimate = useQuery({
		// Asked again as an episode is made: the total is of those left.
		queryKey: [...digestKey(id), "audio-estimate", "all", ...left],
		queryFn: ({ signal }) =>
			api("get", "/api/digests/{digest_id}/audio/estimate", {
				path: { digest_id: id },
				signal,
			}),
		enabled: offered,
		retry: false,
		placeholderData: keepPreviousData,
	});
	const startAll = useMutation({
		mutationFn: () =>
			api("post", "/api/digests/{digest_id}/audio", {
				path: { digest_id: id },
			}),
		onSuccess: (episodes) => {
			queryClient.setQueryData<Digest>(
				digestKey(id),
				(old) => old && { ...old, episodes },
			);
			watchAudio(queryClient, id);
		},
		onError: startFailed,
	});
	const found = estimate.data;
	const label = !found
		? null
		: found.cost != null
			? t("digests.audio.estimateCost", {
					length: minutesLabel(found.seconds),
					cost: formatUsd(found.cost, locale),
				})
			: t("digests.audio.estimate", { length: minutesLabel(found.seconds) });
	if (!offered || estimate.isError) return null;
	return (
		<li className={styles.episode}>
			<div className={styles.episodeRow}>
				<span className={styles.lead} />
				<span className={styles.episodeText}>
					{label && (
						<span id={estimateId} className={styles.episodeMeta}>
							{label}
						</span>
					)}
				</span>
				<Button
					isDisabled={IS_DEMO || !label || startAll.isPending}
					onPress={() => startAll.mutate()}
					aria-describedby={label ? estimateId : undefined}
				>
					{t("digests.audio.createAll")}
				</Button>
			</div>
		</li>
	);
}

function startFailed(error: Error) {
	if (isNetworkError(error)) return;
	showToast(
		error instanceof ApiError ? error.message : t("digests.audio.startFailed"),
	);
}

/** One episode's row: Play, its name and length, and its transcript's
    chevron; or its estimate, progress or problem under its name, with
    Create or Cancel at the row's end. The transcript unfolds under it. */
function EpisodeRow({ digest, audio }: { digest: Digest; audio: Episode }) {
	const queryClient = useQueryClient();
	const { locale } = useLocale();
	const { id } = digest;
	const { number } = audio;
	const making = audio.status === "making";
	const queued = audio.status === "queued";
	const pruned = audio.status === "ready" && !audio.file;
	const offered = !making && !queued && (audio.status !== "ready" || pruned);
	const estimate = useAudioEstimate(id, number, offered);

	useEffect(() => {
		if ((making || queued) && !isWatched(id)) watchAudio(queryClient, id);
	}, [making, queued, queryClient, id]);

	// The pressed Create or Cancel goes away: the focus moves to the other
	// once it shows and can be pressed. Cancel also goes once the audio is
	// ready or failed: a focus it had moves to Play or Create.
	const row = useRef<HTMLDivElement>(null);
	const hadCancel = useRef(false);
	const active = making || queued;
	const wasActive = useRef(active);
	useEffect(() => {
		const ended = wasActive.current && !active;
		wasActive.current = active;
		if (!ended || !hadCancel.current) return;
		hadCancel.current = false;
		if (document.activeElement !== document.body) return;
		if (audio.status === "ready") row.current?.querySelector("button")?.focus();
		else setRefocus("create");
	});
	const cancelBox = useRef<HTMLSpanElement>(null);
	const createBox = useRef<HTMLSpanElement>(null);
	const estimateId = useId();
	const nameId = useId();
	const actionId = useId();
	// "Create Overview": of several episodes, each row's button names its own.
	const named = digest.episodes.length > 1 && {
		id: actionId,
		"aria-labelledby": `${actionId} ${nameId}`,
	};
	const [refocus, setRefocus] = useState<"cancel" | "create" | null>(null);
	useEffect(() => {
		if (!refocus) return;
		const box = refocus === "cancel" ? cancelBox : createBox;
		const button = box.current?.querySelector<HTMLButtonElement>(
			"button:not([disabled])",
		);
		if (!button) return;
		setRefocus(null);
		button.focus();
	});

	const update = (change: (old: Episode) => Episode) =>
		queryClient.setQueryData<Digest>(
			digestKey(id),
			(old) =>
				old && {
					...old,
					episodes: old.episodes.map((episode) =>
						episode.number === number ? change(episode) : episode,
					),
				},
		);
	const start = useMutation({
		mutationFn: () =>
			api("post", "/api/digests/{digest_id}/episodes/{number}/audio", {
				path: { digest_id: id, number },
			}),
		onSuccess: (next) => {
			update(() => next);
			watchAudio(queryClient, id);
			setRefocus("cancel");
		},
		onError: startFailed,
	});
	const cancel = useMutation({
		mutationFn: () =>
			api("post", "/api/digests/{digest_id}/episodes/{number}/audio/cancel", {
				path: { digest_id: id, number },
			}),
		onSuccess: () => {
			// Unless it ended meanwhile: the server cancels only a job still
			// being made.
			update((old) =>
				old.status === "making" || old.status === "queued"
					? { ...old, status: "cancelled", progress: null }
					: old,
			);
			void queryClient.invalidateQueries({ queryKey: digestKey(id) });
			setRefocus("create");
		},
	});

	const sameProblem =
		estimate.error instanceof ApiError &&
		estimate.error.code === audio.error?.code;
	const found = estimate.data;
	const length = found ? minutesLabel(found.seconds) : null;
	// Made before and deleted by Keep audio files; a kept script alone, after
	// a failure or Cancel, is a first audio still.
	const again = pruned;
	const estimateLabel = !length
		? null
		: found?.cost != null
			? t("digests.audio.estimateCost", {
					length,
					cost: formatUsd(found.cost, locale),
				})
			: t("digests.audio.estimate", { length });

	const name = episodeName(digest, audio);
	const [isOpen, setOpen] = useState(false);
	const playable = audio.status === "ready" && !!audio.file;
	// Under the name: what it costs, how far it is, or what went wrong.
	const below = making ? (
		<ProgressBar
			label={t("digests.audio.making")}
			value={audio.progress ?? 0}
		/>
	) : queued ? (
		<span className={styles.episodeMeta}>{t("digests.audio.queued")}</span>
	) : audio.error ? (
		<span className={styles.failed}>
			{problemMessage(audio.error.code, audio.error.detail, audio.error.said)}
			<SetupLinks code={audio.error.code} />
		</span>
	) : pruned ? (
		<span className={styles.episodeMeta}>{t("digests.audio.pruned")}</span>
	) : audio.status === "cancelled" ? (
		<span className={styles.episodeMeta} role="status">
			{t("digests.audio.cancelled")}
		</span>
	) : null;
	const estimateLine =
		offered &&
		(estimate.isError
			? // The same setup problem as the failure above says nothing new.
				!sameProblem && (
					<span className={styles.failed}>
						{estimate.error.message}
						{estimate.error instanceof ApiError && (
							<SetupLinks code={estimate.error.code} />
						)}
					</span>
				)
			: estimateLabel && (
					<span id={estimateId} className={styles.episodeMeta}>
						{estimateLabel}
					</span>
				));
	return (
		<li className={styles.episode}>
			<Fold isOpen={isOpen} onOpenChange={setOpen}>
				<div ref={row} className={styles.episodeRow}>
					<span className={styles.lead}>
						{playable && (
							<IconButton
								label={t("digests.audio.playEpisode", { episode: name })}
								tooltip={t("digests.audio.play")}
								icon={<PlayIcon />}
								onPress={() => playFrom(digest, number)}
							/>
						)}
					</span>
					<span className={styles.episodeText}>
						<span id={nameId} dir="auto" className={styles.episodeName}>
							{name}
						</span>
						{below}
						{estimateLine}
					</span>
					{playable && audio.seconds !== null && (
						<span className={styles.episodeMeta}>
							{minutesLabel(audio.seconds)}
						</span>
					)}
					{(making || queued) && (
						<span ref={cancelBox} className={styles.episodeAction}>
							<Button
								{...named}
								onFocus={() => {
									hadCancel.current = true;
								}}
								// Gone from the page, it keeps the focus it had.
								onBlur={() => {
									if (cancelBox.current) hadCancel.current = false;
								}}
								isDisabled={IS_DEMO || cancel.isPending}
								onPress={() => cancel.mutate()}
							>
								{t("digests.audio.cancel")}
							</Button>
						</span>
					)}
					{offered && !estimate.isError && (
						<span ref={createBox} className={styles.episodeAction}>
							<Button
								{...named}
								isDisabled={IS_DEMO || !estimateLabel || start.isPending}
								onPress={() => start.mutate()}
								aria-describedby={estimateLabel ? estimateId : undefined}
							>
								{t(
									again
										? "digests.audio.recreate"
										: "digests.audio.createEpisode",
								)}
							</Button>
						</span>
					)}
					{audio.script && (
						<IconButton
							slot="trigger"
							label={t("digests.audio.transcriptOf", { episode: name })}
							tooltip={t("digests.audio.transcript")}
							icon={isOpen ? <ChevronUpIcon /> : <ChevronDownIcon />}
						/>
					)}
				</div>
				{audio.script && (
					<FoldPanel>
						{isOpen && (
							<div className={styles.transcript} lang={digest.lang}>
								{audio.script}
							</div>
						)}
					</FoldPanel>
				)}
			</Fold>
		</li>
	);
}
