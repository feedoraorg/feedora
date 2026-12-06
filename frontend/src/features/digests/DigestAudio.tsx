import { useMutation, useQueryClient } from "@tanstack/react-query";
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
import { play } from "../player/player";
import { isNetworkError } from "../status/status";
import { SetupLinks } from "../summary/SummaryCard";
import { isWatched, minutesLabel, useAudioEstimate, watchAudio } from "./audio";
import styles from "./Digests.module.css";
import { digestKey, scopeLabel } from "./digests";

/** A text digest's audio (product §8), its first episode's. */
export function DigestAudio({ digest }: { digest: Digest }) {
	const [first] = digest.episodes;
	return first ? <EpisodeAudio digest={digest} audio={first} /> : null;
}

/** An audio digest episode: Create audio digest with its length and cost,
    its progress with Cancel, then the audio and its transcript; Re-create
    audio once Keep audio files deleted its file. */
function EpisodeAudio({ digest, audio }: { digest: Digest; audio: Episode }) {
	const queryClient = useQueryClient();
	const { locale } = useLocale();
	const { id } = digest;
	const { number } = audio;
	const making = audio.status === "making";
	const pruned = audio.status === "ready" && !audio.file;
	const offered = !making && (audio.status !== "ready" || pruned);
	const estimate = useAudioEstimate(id, number, offered);

	useEffect(() => {
		if (making && !isWatched(id)) watchAudio(queryClient, id);
	}, [making, queryClient, id]);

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
				old.status === "making"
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
		<section className={styles.audio} aria-labelledby={`audio-${id}`}>
			<h3 id={`audio-${id}`} className={styles.audioTitle}>
				<HeadphonesIcon />
				{t("digests.audio.label")}
			</h3>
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
					<Button
						variant="primary"
						onPress={() =>
							play({
								kind: "digest",
								id,
								part: number,
								title: scopeLabel(digest),
							})
						}
					>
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
							{t(again ? "digests.audio.recreate" : "digests.audio.create")}
						</Button>
						{estimateLabel && (
							<span id={estimateId} className={styles.muted}>
								{estimateLabel}
							</span>
						)}
					</div>
				))}
			{audio.script && (
				<Disclosure title={t("digests.audio.transcript")}>
					<div className={styles.transcript} lang={digest.lang}>
						{audio.script}
					</div>
				</Disclosure>
			)}
		</section>
	);
}
