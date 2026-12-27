// SPDX-License-Identifier: AGPL-3.0-only

import { type QueryClient, useQuery } from "@tanstack/react-query";
import { navigate } from "../../app/router";
import { ApiError, api } from "../../lib/api";
import type { Digest } from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";
import { showToast } from "../../ui/toasts";
import { digestKey } from "./digests";

/** How often a digest whose audio is being made is read again. */
const AUDIO_POLL_MS = 2000;

export function useAudioEstimate(id: number, number: number, enabled: boolean) {
	return useQuery({
		queryKey: [...digestKey(id), "audio-estimate", number],
		queryFn: ({ signal }) =>
			api("get", "/api/digests/{digest_id}/episodes/{number}/audio/estimate", {
				path: { digest_id: id, number },
				signal,
			}),
		enabled,
		retry: false,
	});
}

/** "12 min", at least 1. */
export function minutesLabel(seconds: number): string {
	return plural("digests.audio.minutes", Math.max(1, Math.round(seconds / 60)));
}

/** The digests being watched, each with the generation of its watch: a
    newer watch, or stopWatching, makes an older one's answers stale. */
const watches = new Map<number, number>();
let generation = 0;

/** Reads digest `id` again until none of its episodes is being made or
    waits for it, also after its page is left, then says in a toast whether
    the last one made is ready. A call
    for a digest already watched starts over, so an answer read before a new
    start can't end the new watch. */
export function watchAudio(queryClient: QueryClient, id: number): void {
	const mine = ++generation;
	watches.set(id, mine);
	const isCurrent = () => watches.get(id) === mine;
	const check = async () => {
		if (!isCurrent()) return;
		let digest: Digest;
		try {
			digest = await api("get", "/api/digests/{digest_id}", {
				path: { digest_id: id },
			});
		} catch (error) {
			if (!isCurrent()) return;
			// Deleted meanwhile, or signed out: nothing more to watch. A
			// network or server failure is tried again.
			if (
				error instanceof ApiError &&
				error.status >= 400 &&
				error.status < 500
			) {
				watches.delete(id);
				return;
			}
			setTimeout(check, AUDIO_POLL_MS);
			return;
		}
		if (!isCurrent()) return;
		queryClient.setQueryData(digestKey(id), digest);
		const pending = digest.episodes.some(
			(episode) => episode.status === "making" || episode.status === "queued",
		);
		if (pending) {
			setTimeout(check, AUDIO_POLL_MS);
			return;
		}
		watches.delete(id);
		const last = digest.episodes.findLast((episode) => episode.status !== null);
		const status = last?.status;
		if (status !== "ready" && status !== "failed") return;
		showToast(
			t(status === "ready" ? "digests.audio.ready" : "digests.audio.failed"),
			{
				action: {
					label: t("digests.audio.open"),
					onAction: () => navigate({ view: "digests", id }),
				},
			},
		);
	};
	setTimeout(check, AUDIO_POLL_MS);
}

/** Whether digest `id` is being watched. */
export function isWatched(id: number): boolean {
	return watches.has(id);
}

/** Stops watching digest `id`, as when it's deleted: an answer on its way
    is dropped. */
export function stopWatching(id: number): void {
	watches.delete(id);
}
