import { expect, test } from "vitest";
import {
	articleTime,
	elapsedUnit,
	formatDate,
	isoDate,
	readingMinutes,
	timeAgo,
} from "./time";

const NOW = Date.parse("2026-11-03T12:00:00Z");
const ago = (ms: number) => new Date(NOW - ms).toISOString();
const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

function at(iso: string, timeZone = "UTC") {
	return timeAgo(iso, NOW, timeZone, "en");
}

test("recent times count minutes, hours, then days", () => {
	expect(at(ago(30_000))).toBe("now");
	expect(at(ago(MINUTE))).toBe("1 min");
	expect(at(ago(59 * MINUTE + 59_000))).toBe("59 min");
	expect(at(ago(HOUR))).toBe("1 hr");
	expect(at(ago(23 * HOUR))).toBe("23 hr");
	expect(at(ago(DAY))).toBe("1 day");
	expect(at(ago(6 * DAY))).toBe("6 days");
});

test("a time slightly ahead of the device's clock is now", () => {
	expect(at(ago(-5 * MINUTE))).toBe("now");
});

test("after a week, the date in the app's time zone", () => {
	expect(at("2026-10-20T10:00:00Z")).toBe("Oct 20");
	// Late evening in UTC is the next day in Tokyo.
	expect(at("2026-10-20T22:00:00Z", "Asia/Tokyo")).toBe("Oct 21");
	expect(at("2025-12-31T10:00:00Z")).toBe("Dec 31, 2025");
});

test("a date is absolute, in the app's time zone", () => {
	const iso = "2026-11-03T23:30:00Z";
	expect(formatDate(iso, "UTC", "en")).toBe("Nov 3, 2026, 11:30 PM");
	expect(formatDate(iso, "Europe/Paris", "en")).toBe("Nov 4, 2026, 12:30 AM");
});

test("dates follow the locale's region: 24-hour times and day first in France", () => {
	const iso = "2026-11-03T23:30:00Z";
	expect(formatDate(iso, "Europe/Paris", "en-FR")).toBe("4 Nov 2026, 00:30");
	expect(timeAgo("2026-10-20T10:00:00Z", NOW, "UTC", "en-FR")).toBe("20 Oct");
	expect(timeAgo("2025-12-31T10:00:00Z", NOW, "UTC", "en-FR")).toBe(
		"31 Dec 2025",
	);
});

test("reading time rounds up to the minute, at least one", () => {
	expect(readingMinutes(0)).toBe(1);
	expect(readingMinutes(60)).toBe(1);
	expect(readingMinutes(61)).toBe(2);
	expect(readingMinutes(150)).toBe(3);
	expect(readingMinutes(600)).toBe(10);
});

test("an article's time is its publisher's date, else when it was first seen", () => {
	const first_seen_at = "2026-11-03T11:00:00Z";
	expect(
		articleTime({ published_at: "2026-11-02T08:00:00Z", first_seen_at }),
	).toBe("2026-11-02T08:00:00Z");
	expect(articleTime({ published_at: null, first_seen_at })).toBe(
		first_seen_at,
	);
});

test("the ISO date is the calendar day in the app's time zone", () => {
	expect(isoDate("2026-01-05T23:30:00Z", "UTC")).toBe("2026-01-05");
	expect(isoDate("2026-01-05T23:30:00Z", "Asia/Tokyo")).toBe("2026-01-06");
	expect(isoDate("2026-01-05T02:00:00Z", "America/New_York")).toBe(
		"2026-01-04",
	);
});

test("elapsedUnit shows one unit, rounded up", () => {
	const HOUR = 60 * MINUTE;
	const DAY = 24 * HOUR;
	expect(elapsedUnit(ago(0), NOW, "en")).toBe("1 minute");
	expect(elapsedUnit(ago(10_000), NOW, "en")).toBe("1 minute");
	expect(elapsedUnit(ago(MINUTE + 1), NOW, "en")).toBe("2 minutes");
	expect(elapsedUnit(ago(59 * MINUTE), NOW, "en")).toBe("59 minutes");
	expect(elapsedUnit(ago(59 * MINUTE + 1), NOW, "en")).toBe("1 hour");
	expect(elapsedUnit(ago(HOUR), NOW, "en")).toBe("1 hour");
	expect(elapsedUnit(ago(2.5 * HOUR), NOW, "en")).toBe("3 hours");
	expect(elapsedUnit(ago(23 * HOUR), NOW, "en")).toBe("23 hours");
	expect(elapsedUnit(ago(23 * HOUR + 1), NOW, "en")).toBe("1 day");
	expect(elapsedUnit(ago(DAY + 1), NOW, "en")).toBe("2 days");
	expect(elapsedUnit(ago(12 * DAY), NOW, "en")).toBe("12 days");
	// A clock a little behind the server's never shows less than a minute.
	expect(elapsedUnit(ago(-5000), NOW, "en")).toBe("1 minute");
	expect(elapsedUnit(ago(2.5 * HOUR), NOW, "fr")).toBe("3\u00a0heures");
	expect(elapsedUnit(ago(DAY), NOW, "fr")).toBe("1\u00a0jour");
});
