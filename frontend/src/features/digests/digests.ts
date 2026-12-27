// SPDX-License-Identifier: AGPL-3.0-only

import { useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";
import type { DigestRow, Source } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";

export const DIGESTS_KEY = ["digests"] as const;

export function digestKey(id: number) {
	return ["digests", id] as const;
}

/** The Digests page, no digest open. */
export const HOME = { view: "digests", id: null } as const;

const FORM_KEY = "feedora.digest.form";

/** The list views a digest can be of (product §8). */
export type DigestView =
	"stream" | "today" | "picked" | "source" | "topic" | "saved" | "category";
const VIEWS: readonly DigestView[] = ["source", "topic", "saved", "category"];

/** The form's last From, remembered on this device: a view and its id
    (null for the Stream, Today and Picked). */
export type FormChoice = { view: DigestView; id: number | null };

export const STREAM: FormChoice = { view: "stream", id: null };
export const TODAY: FormChoice = { view: "today", id: null };
export const PICKED: FormChoice = { view: "picked", id: null };

export function storedChoice(): FormChoice {
	try {
		const { view, id } = JSON.parse(localStorage.getItem(FORM_KEY) ?? "{}");
		if (view === "today") return TODAY;
		if (view === "picked") return PICKED;
		if (VIEWS.includes(view))
			return Number.isSafeInteger(id) && id > 0 ? { view, id } : STREAM;
		return STREAM;
	} catch {
		return STREAM;
	}
}

// Write digest in Picked's header: the Digests page opens on New digest.
let isNewDigestAsked = false;

/** Opens New digest, which opens on Picked while articles are picked,
    from Picked's own header (product §8). */
export function askNewDigest() {
	isNewDigestAsked = true;
}

/** Whether New digest was asked for, until answered. */
export function newDigestAsked(): boolean {
	return isNewDigestAsked;
}

/** New digest opened, or another view did before the Digests page
    showed: it was answered. */
export function answerNewDigest() {
	isNewDigestAsked = false;
}

export function storeChoice(choice: FormChoice) {
	try {
		localStorage.setItem(FORM_KEY, JSON.stringify(choice));
	} catch {
		// Not remembered: the form opens on the Stream.
	}
}

export function useDigests() {
	return useQuery({
		queryKey: DIGESTS_KEY,
		queryFn: ({ signal }) => api("get", "/api/digests", { signal }),
	});
}

export function useDigest(id: number) {
	return useQuery({
		queryKey: digestKey(id),
		queryFn: ({ signal }) =>
			api("get", "/api/digests/{digest_id}", {
				path: { digest_id: id },
				signal,
			}),
	});
}

export function useEstimate({ view, id }: FormChoice) {
	return useQuery({
		queryKey: ["digests", "estimate", view, id],
		queryFn: ({ signal }) =>
			api("get", "/api/digests/estimate", { query: { view, id }, signal }),
		retry: false,
	});
}

/** The From choice of Stream: "Stream (all sources)", or "Stream" while a
    source is left out of it (product §8). */
export function streamChoiceLabel(sources: readonly Source[] | undefined) {
	return t(
		sources?.some(({ in_stream }) => !in_stream)
			? "view.stream"
			: "digests.stream",
	);
}

/** What a digest is of: "Hacker News", "Stream (all sources)", "Today",
    "Picked". */
export function scopeLabel(digest: Pick<DigestRow, "scope">): string {
	if (digest.scope.name) return digest.scope.name;
	const { view } = digest.scope;
	return t(
		view === "picked"
			? "view.picked"
			: view === "today"
				? "view.today"
				: "digests.stream",
	);
}
