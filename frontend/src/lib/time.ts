import { t } from "./i18n";

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

// Formatters are slow to create, and every row of the list needs one.
const formatters = new Map<string, Intl.NumberFormat | Intl.DateTimeFormat>();

function cached<F extends Intl.NumberFormat | Intl.DateTimeFormat>(
	key: string,
	create: () => F,
): F {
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

// An average adult reading speed in words per minute.
const WORDS_PER_MINUTE = 230;

/** The minutes it takes to read `words`, at least 1. */
export function readingMinutes(words: number): number {
	return Math.max(1, Math.round(words / WORDS_PER_MINUTE));
}

/** The time an article shows: its publisher's date, or when Feedora first
    saw it if the feed gives none. */
export function articleTime(item: {
	published_at: string | null;
	first_seen_at: string;
}): string {
	return item.published_at ?? item.first_seen_at;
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
