import { expect, test } from "vitest";
import { siteOf, timeLeft, viewUrl } from "./signIn";

test("the time left counts down to 0:00", () => {
	const at = "2026-11-26T12:15:00Z";
	const now = Date.parse("2026-11-26T12:00:00Z");
	expect(timeLeft(at, now)).toBe("15:00");
	expect(timeLeft(at, now + 1)).toBe("15:00");
	expect(timeLeft(at, now + 1000)).toBe("14:59");
	expect(timeLeft(at, now + 14 * 60_000 + 51_000)).toBe("0:09");
	expect(timeLeft(at, now + 20 * 60_000)).toBe("0:00");
});

test("the view is on the page's own origin", () => {
	expect(viewUrl({ protocol: "https:", host: "feedora.example.com" })).toBe(
		"wss://feedora.example.com/api/browser/view",
	);
	expect(viewUrl({ protocol: "http:", host: "localhost:5173" })).toBe(
		"ws://localhost:5173/api/browser/view",
	);
});

test("a site is named by its host", () => {
	expect(siteOf("https://www.reddit.com/")).toBe("www.reddit.com");
	expect(siteOf("reddit.com")).toBe("reddit.com");
});
