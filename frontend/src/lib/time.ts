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
