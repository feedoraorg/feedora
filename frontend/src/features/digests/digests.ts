import { useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";
import type { DigestRow } from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";

export const DIGESTS_KEY = ["digests"] as const;

export function digestKey(id: number) {
	return ["digests", id] as const;
}

/** The days a digest can look back, as the form offers them. */
export const DAYS = [1, 2, 3, 7, 14, 30] as const;

const FORM_KEY = "feedora.digest.form";

/** The form's last scope and days, remembered on this device. */
export type FormChoice = { source: number | null; days: number };

export function storedChoice(): FormChoice {
	try {
		const { source, days } = JSON.parse(localStorage.getItem(FORM_KEY) ?? "{}");
		return {
			source: Number.isSafeInteger(source) && source > 0 ? source : null,
			days: DAYS.includes(days) ? days : 1,
		};
	} catch {
		return { source: null, days: 1 };
	}
}

export function storeChoice(choice: FormChoice) {
	try {
		localStorage.setItem(FORM_KEY, JSON.stringify(choice));
	} catch {
		// Not remembered: the form opens on the Stream and 1 day.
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

export function useEstimate({ source, days }: FormChoice) {
	return useQuery({
		queryKey: ["digests", "estimate", source, days],
		queryFn: ({ signal }) =>
			api("get", "/api/digests/estimate", { query: { source, days }, signal }),
		retry: false,
	});
}

/** What a digest is of: "Le Monde · 3 days". */
export function scopeLabel(digest: Pick<DigestRow, "source" | "days">): string {
	const scope = digest.source?.title ?? t("digests.stream");
	return `${scope} · ${plural("digests.dayCount", digest.days)}`;
}
