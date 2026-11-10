import { useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";
import type { SourceStats } from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";

export const SOURCE_STATS_KEY = ["source-stats"] as const;

/** The days the figures cover (sources/stats.py). */
const WINDOW_DAYS = 30;

/** What each source brought in the last 30 days and what became of it. */
export function useSourceStats() {
	return useQuery({
		queryKey: SOURCE_STATS_KEY,
		queryFn: ({ signal }) => api("get", "/api/sources/stats", { signal }),
	});
}

/** The articles that weren't hidden: those the other figures count. */
const shown = (stats: SourceStats) => stats.arrived - stats.hidden;

/** "84 · about 20 a week". */
export function arrivedLabel(stats: SourceStats, locale: string): string {
	const count = stats.arrived.toLocaleString(locale);
	if (stats.arrived === 0) return count;
	const weekly = Math.round((stats.arrived * 7) / WINDOW_DAYS);
	const rate =
		weekly < 1
			? t("sourceStats.weeklyUnder1")
			: t("sourceStats.weekly", { count: weekly.toLocaleString(locale) });
	return t("sourceStats.countRate", { count, rate });
}

/** The share of the shown articles that were opened, as a whole percent. */
export function openedPercent(stats: SourceStats): number {
	const of = shown(stats);
	return of === 0 ? 0 : Math.round((stats.opened / of) * 100);
}

/** "23 · 27%". */
export function openedLabel(stats: SourceStats, locale: string): string {
	const count = stats.opened.toLocaleString(locale);
	if (shown(stats) === 0) return count;
	return t("sourceStats.countPercent", {
		count,
		percent: openedPercent(stats),
	});
}

/** "1 h 40 min", "40 min", "2 h"; "less than 1 min" for a few seconds. */
export function durationLabel(seconds: number): string {
	const minutes = Math.round(seconds / 60);
	if (minutes === 0) {
		return seconds === 0
			? t("sourceStats.minutes", { count: 0 })
			: t("sourceStats.underMinute");
	}
	const hours = Math.floor(minutes / 60);
	const rest = minutes % 60;
	if (hours === 0) return t("sourceStats.minutes", { count: rest });
	if (rest === 0) return t("sourceStats.hours", { count: hours });
	return t("sourceStats.hoursMinutes", { hours, minutes: rest });
}

/** The System page's line: "84 new · 27% opened · 1 h 40 min read in 30
    days". */
export function statsLine(stats: SourceStats, locale: string): string {
	if (stats.arrived === 0) return t("sourceStats.line.none");
	if (shown(stats) === 0) {
		return plural("sourceStats.allHidden", stats.arrived, {
			count: stats.arrived.toLocaleString(locale),
		});
	}
	return plural("sourceStats.line", stats.arrived, {
		count: stats.arrived.toLocaleString(locale),
		opened: openedPercent(stats),
		time: durationLabel(stats.read_seconds),
	});
}

/** "12 / 3". */
export function feedbackLabel(stats: SourceStats, locale: string): string {
	return t("sourceStats.likedDisliked", {
		liked: stats.liked.toLocaleString(locale),
		disliked: stats.disliked.toLocaleString(locale),
	});
}
