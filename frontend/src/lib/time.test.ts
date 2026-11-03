import { expect, test } from "vitest";
import { timeAgo } from "./time";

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
