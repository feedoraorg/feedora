import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";
import { useLocale } from "react-aria-components";
import { ApiError, api, problemMessage } from "../../lib/api";
import type { Digest, Episode } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Disclosure } from "../../ui/Disclosure";
import { HeadphonesIcon } from "../../ui/icons/icons";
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

/** A text digest's audio (product §8), a row of its AI card: its one
    episode, or Play all and Create all over a themed digest's episodes,
    each with its name, folded under Episodes (N) so that the digest's text
    starts on the first screen. Its first buttons share the row's heading.
    They unfold while one is made or waits its turn, to show its progress. */
export function DigestAudio({ digest }: { digest: Digest }) {
	const { id, episodes } = digest;
	const [first] = episodes;
	const busy = episodes.some(
		(episode) => episode.status === "making" || episode.status === "queued",
	);
	const [isOpen, setOpen] = useState(busy);
	useEffect(() => {
		if (busy) setOpen(true);
	}, [busy]);
	if (!first) return null;
	const several = episodes.length > 1;
	return (
		<section className={styles.audio} aria-labelledby={`audio-${id}`}>
			<h3 id={`audio-${id}`} className={styles.audioTitle}>
				<HeadphonesIcon />
				{t("digests.audio.label")}
			</h3>
			{several ? (
				<>
					<AllEpisodes digest={digest} />
					<Disclosure
						title={t("digests.audio.episodes", { count: episodes.length })}
						isOpen={isOpen}
						onOpenChange={setOpen}
					>
						<ol className={styles.episodes}>
							{episodes.map((episode) => (
								<li key={episode.number} className={styles.episode}>
									<h5 className={styles.episodeName}>
										{episodeName(digest, episode)}
									</h5>
									<EpisodeAudio digest={digest} audio={episode} />
								</li>
							))}
						</ol>
					</Disclosure>
				</>
			) : (
				<EpisodeAudio digest={digest} audio={first} />
			)}
		</section>
	);
}

/** An episode's name: Overview, its theme's or Other stories. */
export function episodeName(digest: Digest, episode: Episode): string {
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

/** Play all and Create all, with the total length and cost of the
    episodes not made yet. */
function AllEpisodes({ digest }: { digest: Digest }) {
	const queryClient = useQueryClient();
	const { locale } = useLocale();
	const { id } = digest;
	const estimateId = useId();
	const queue = made(digest);
	const offered = digest.episodes.some(
		(episode) =>
			episode.status === null ||
			episode.status === "failed" ||
			episode.status === "cancelled",
	);
	const estimate = useQuery({
		queryKey: [...digestKey(id), "audio-estimate", "all"],
		queryFn: ({ signal }) =>
			api("get", "/api/digests/{digest_id}/audio/estimate", {
				path: { digest_id: id },
				signal,
			}),
		enabled: offered,
		retry: false,
	});
	const startAll = useMutation({
		mutationFn: () =>
			api("post", "/api/digests/{digest_id}/audio", {
				path: { digest_id: id },
			}),
		networkMode: "always",
		onSuccess: (episodes) => {
			queryClient.setQueryData<Digest>(
				digestKey(id),
				(old) => old && { ...old, episodes },
			);
			watchAudio(queryClient, id);
		},
		onError: (error) => {
			if (isNetworkError(error)) return;
			showToast(
				error instanceof ApiError
					? error.message
					: t("digests.audio.startFailed"),
			);
		},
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
	if (!queue.length && !offered) return null;
	return (
		<div className={styles.ready}>
			{queue.length > 0 && (
				<Button onPress={() => playFrom(digest, 0)}>
					<PlayIcon />
					{t("digests.audio.playAll")}
				</Button>
			)}
			{offered && !estimate.isError && (
				<>
					<Button
						isDisabled={!label || startAll.isPending}
						onPress={() => startAll.mutate()}
						aria-describedby={label ? estimateId : undefined}
					>
						{t("digests.audio.createAll")}
					</Button>
					{label && (
						<span id={estimateId} className={styles.muted}>
							{label}
						</span>
					)}
				</>
			)}
		</div>
	);
}

function EpisodeAudio({ digest, audio }: { digest: Digest; audio: Episode }) {
	const queryClient = useQueryClient();
	const { locale } = useLocale();
	const { id } = digest;
	const { number } = audio;
	const making = audio.status === "making";
	const queued = audio.status === "queued";
	const several = digest.episodes.length > 1;
	const pruned = audio.status === "ready" && !audio.file;
	const offered = !making && !queued && (audio.status !== "ready" || pruned);
	const estimate = useAudioEstimate(id, number, offered);

	useEffect(() => {
		if ((making || queued) && !isWatched(id)) watchAudio(queryClient, id);
	}, [making, queued, queryClient, id]);

	// The pressed Create or Cancel goes away: the focus moves to the other
	// once it shows and can be pressed.
	const cancelBox = useRef<HTMLDivElement>(null);
	const createBox = useRef<HTMLDivElement>(null);
	const estimateId = useId();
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
		networkMode: "always",
		onSuccess: (next) => {
			update(() => next);
			watchAudio(queryClient, id);
			setRefocus("cancel");
		},
		onError: (error) => {
			if (isNetworkError(error)) return;
			showToast(
				error instanceof ApiError
					? error.message
					: t("digests.audio.startFailed"),
			);
		},
	});
	const cancel = useMutation({
		mutationFn: () =>
			api("post", "/api/digests/{digest_id}/episodes/{number}/audio/cancel", {
				path: { digest_id: id, number },
			}),
		networkMode: "always",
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

	return (
		<>
			{queued && (
				<div className={styles.ready} ref={cancelBox}>
					<span className={styles.muted}>{t("digests.audio.queued")}</span>
					<Button isDisabled={cancel.isPending} onPress={() => cancel.mutate()}>
						{t("digests.audio.cancel")}
					</Button>
				</div>
			)}
			{making && (
				<div className={styles.making} ref={cancelBox}>
					<ProgressBar
						label={t("digests.audio.making")}
						value={audio.progress ?? 0}
					/>
					<Button isDisabled={cancel.isPending} onPress={() => cancel.mutate()}>
						{t("digests.audio.cancel")}
					</Button>
				</div>
			)}
			{audio.status === "ready" && audio.file && (
				<div className={styles.ready}>
					<Button onPress={() => playFrom(digest, number)}>
						<PlayIcon />
						{t("digests.audio.play")}
					</Button>
					{audio.seconds !== null && (
						<span className={styles.muted}>{minutesLabel(audio.seconds)}</span>
					)}
				</div>
			)}
			{pruned && <p className={styles.muted}>{t("digests.audio.pruned")}</p>}
			{audio.status === "cancelled" && (
				<p className={styles.muted} role="status">
					{t("digests.audio.cancelled")}
				</p>
			)}
			{audio.error && (
				<p className={styles.failed}>
					{problemMessage(
						audio.error.code,
						audio.error.detail,
						audio.error.said,
					)}
					<SetupLinks code={audio.error.code} />
				</p>
			)}
			{offered &&
				(estimate.isError ? (
					// The same setup problem as the failure above says nothing new.
					!sameProblem && (
						<p className={styles.failed}>
							{estimate.error.message}
							{estimate.error instanceof ApiError && (
								<SetupLinks code={estimate.error.code} />
							)}
						</p>
					)
				) : (
					<div className={styles.ready} ref={createBox}>
						<Button
							isDisabled={!estimateLabel || start.isPending}
							onPress={() => start.mutate()}
							aria-describedby={estimateLabel ? estimateId : undefined}
						>
							{t(
								again
									? "digests.audio.recreate"
									: several
										? "digests.audio.createEpisode"
										: "digests.audio.create",
							)}
						</Button>
						{estimateLabel && (
							<span id={estimateId} className={styles.muted}>
								{estimateLabel}
							</span>
						)}
					</div>
				))}
			{audio.script && (
				<Disclosure
					title={t("digests.audio.transcript")}
					level={several ? 6 : 4}
				>
					<div className={styles.transcript} lang={digest.lang}>
						{audio.script}
					</div>
				</Disclosure>
			)}
		</>
	);
}
