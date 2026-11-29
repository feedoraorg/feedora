import { useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";
import type { ModelUsage, MonthUsage } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";

export const USAGE_KEY = ["ai", "usage"] as const;

/** The AI calls per model setting and month, newest month first. */
export function useUsage() {
	return useQuery({
		queryKey: USAGE_KEY,
		queryFn: ({ signal }) => api("get", "/api/ai/usage", { signal }),
	});
}

/** A model setting's name, as in its settings group. */
export function kindName(kind: ModelUsage["kind"]): string {
	return t(`models.${kind}`);
}

/** A task's name in the prompt versions, from the server's task names. */
export function taskName(task: string): string {
	if (task === "summary") return t("usage.task.summary");
	if (task === "discussion_summary") return t("usage.task.discussionSummary");
	if (task === "chat") return t("usage.task.chat");
	if (task === "digest_opening") return t("usage.task.digestOpening");
	if (task === "digest_sections") return t("usage.task.digestSections");
	if (task === "digest_briefs") return t("usage.task.digestBriefs");
	if (task === "audio_sections") return t("usage.task.audioSections");
	if (task === "audio_briefs") return t("usage.task.audioBriefs");
	if (task === "audio_themes") return t("usage.task.audioThemes");
	if (task === "topic_suggestions") return t("usage.task.topicSuggestions");
	if (task === "feed_discovery") return t("usage.task.feedDiscovery");
	return task;
}

/** "November 2026", in the interface's language; `month` is "2026-11". */
export function monthName(month: string, locale: string): string {
	const [year = 1970, number = 1] = month.split("-").map(Number);
	return new Intl.DateTimeFormat(locale, {
		month: "long",
		year: "numeric",
		// The month's own name, whatever the device's zone.
		timeZone: "UTC",
	}).format(Date.UTC(year, number - 1, 1));
}

/** An amount in USD, with a plain "$" (never "US$" or "$US") and the regional
    number format, in cents: "less than $0.01" below one cent. */
export function formatUsd(amount: number, locale: string): string {
	const cents = (value: number) =>
		new Intl.NumberFormat(locale, {
			style: "currency",
			currency: "USD",
			currencyDisplay: "narrowSymbol",
			minimumFractionDigits: 2,
			maximumFractionDigits: 2,
		}).format(value);
	return amount > 0 && amount < 0.01
		? t("usage.lessThan", { cost: cents(0.01) })
		: cents(amount);
}

/** The estimated cost, in lowercase to read inside a sentence too: unknown when no call had a price, at least the known
    part when some had none. */
export function costLabel(
	usage: Pick<ModelUsage, "calls" | "cost" | "uncosted_calls">,
	locale: string,
): string {
	if (usage.calls === 0) return formatUsd(0, locale);
	if (usage.cost === null) return t("usage.unknown");
	const cost = formatUsd(usage.cost, locale);
	if (usage.uncosted_calls === 0) return cost;
	// "At least less than $0.01" says nothing: the known part rounds to nothing.
	return usage.cost < 0.01 ? t("usage.unknown") : t("usage.atLeast", { cost });
}

export type Counts = Omit<ModelUsage, "kind">;

/** The month's model settings added up, as the table's total line. */
export function monthTotal(month: MonthUsage): Counts {
	const known = month.models.filter((usage) => usage.cost !== null);
	return {
		calls: sum(month.models, "calls"),
		tokens_in: sum(month.models, "tokens_in"),
		tokens_out: sum(month.models, "tokens_out"),
		cost: known.length
			? known.reduce((total, usage) => total + (usage.cost ?? 0), 0)
			: null,
		uncosted_calls: sum(month.models, "uncosted_calls"),
	};
}

function sum(
	models: ModelUsage[],
	field: "calls" | "tokens_in" | "tokens_out" | "uncosted_calls",
): number {
	return models.reduce((total, usage) => total + usage[field], 0);
}
