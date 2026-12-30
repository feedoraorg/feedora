// SPDX-License-Identifier: AGPL-3.0-only

import { t } from "./i18n";

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

type Format = Intl.NumberFormat | Intl.DateTimeFormat | Intl.RelativeTimeFormat;

// Formatters are slow to create, and every row of the list needs one.
const formatters = new Map<string, Format>();

function cached<F extends Format>(key: string, create: () => F): F {
	let format = formatters.get(key);
	if (!format) {
		format = create();
		formatters.set(key, format);
	}
	return format as F;
}

/** How long ago `iso` was at time `now`, in short words ("5 min", "3 hr",
    "2 days"); after a week, the date in `timeZone` ("Oct 12", with the year
    when it isn't the current one). */
export function timeAgo(
	iso: string,
	now: number,
	timeZone: string,
	locale: string,
): string {
	const date = new Date(iso);
	const elapsed = now - date.getTime();
	if (elapsed < MINUTE) return t("time.now");
	const count = (value: number, unit: "minute" | "hour" | "day") =>
		cached(
			`${locale} ${unit}`,
			() =>
				new Intl.NumberFormat(locale, {
					style: "unit",
					unit,
					unitDisplay: unit === "day" ? "long" : "short",
				}),
		).format(Math.floor(value));
	if (elapsed < HOUR) return count(elapsed / MINUTE, "minute");
	if (elapsed < DAY) return count(elapsed / HOUR, "hour");
	if (elapsed < 7 * DAY) return count(elapsed / DAY, "day");
	const year = cached(
		`${locale} ${timeZone} year`,
		() => new Intl.DateTimeFormat(locale, { year: "numeric", timeZone }),
	);
	const withYear = year.format(date) !== year.format(now);
	return cached(
		`${locale} ${timeZone} ${withYear}`,
		() =>
			new Intl.DateTimeFormat(locale, {
				month: "short",
				day: "numeric",
				year: withYear ? "numeric" : undefined,
				timeZone,
			}),
	).format(date);
}

/** How long ago `iso` was at time `now`, as a sentence says it: "8 min. ago",
    "now". */
export function timeSince(iso: string, now: number, locale: string): string {
	const elapsed = Math.max(0, now - new Date(iso).getTime());
	const [value, unit] =
		elapsed < MINUTE
			? ([0, "second"] as const)
			: elapsed < HOUR
				? ([elapsed / MINUTE, "minute"] as const)
				: elapsed < DAY
					? ([elapsed / HOUR, "hour"] as const)
					: ([elapsed / DAY, "day"] as const);
	const numeric = value === 0 ? "auto" : "always";
	return cached(
		`${locale} since ${numeric}`,
		() => new Intl.RelativeTimeFormat(locale, { numeric, style: "short" }),
	).format(-Math.floor(value), unit);
}

/** The date and time of `iso` in `timeZone`, such as "Nov 3, 2026, 5:20 PM". */
export function formatDate(iso: string, timeZone: string, locale: string) {
	return cached(
		`${locale} ${timeZone} date`,
		() =>
			new Intl.DateTimeFormat(locale, {
				dateStyle: "medium",
				timeStyle: "short",
				timeZone,
			}),
	).format(new Date(iso));
}

/** The day of `iso` in `timeZone`, such as "Nov 3, 2026". */
export function formatDay(iso: string, timeZone: string, locale: string) {
	return cached(
		`${locale} ${timeZone} day`,
		() => new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeZone }),
	).format(new Date(iso));
}

/** How long it has been from `iso` to `now`, in a single unit rounded up:
    minutes under an hour, hours under a day, then days ("1 minute",
    "3 hours", "12 days"). */
export function elapsedUnit(iso: string, now: number, locale: string): string {
	const elapsed = Math.max(0, now - new Date(iso).getTime());
	const count = (value: number, unit: "minute" | "hour" | "day") =>
		cached(
			`${locale} ${unit} long`,
			() =>
				new Intl.NumberFormat(locale, {
					style: "unit",
					unit,
					unitDisplay: "long",
				}),
		).format(value);
	const minutes = Math.max(1, Math.ceil(elapsed / MINUTE));
	if (minutes < 60) return count(minutes, "minute");
	const hours = Math.ceil(elapsed / HOUR);
	if (hours < 24) return count(hours, "hour");
	return count(Math.ceil(elapsed / DAY), "day");
}

/** The reading time shown for `seconds`: whole minutes, rounded up, at
    least 1. */
export function readingMinutes(seconds: number): number {
	return Math.max(1, Math.ceil(seconds / 60));
}

/** The calendar date of `iso` in `timeZone` as YYYY-MM-DD, which reads the
    same in any language. */
export function isoDate(iso: string, timeZone: string): string {
	const parts = cached(
		`iso ${timeZone}`,
		() =>
			new Intl.DateTimeFormat("en-US", {
				year: "numeric",
				month: "2-digit",
				day: "2-digit",
				timeZone,
			}),
	).formatToParts(new Date(iso));
	const part = (type: Intl.DateTimeFormatPartTypes) =>
		parts.find((p) => p.type === type)?.value ?? "";
	return `${part("year")}-${part("month")}-${part("day")}`;
}
