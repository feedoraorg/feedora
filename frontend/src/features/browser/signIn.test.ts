// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import { ApiError } from "../../lib/api";
import { signInFailure, siteOf, timeLeft, viewUrl } from "./signIn";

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

test("a sign-in that can't open says why, and what to type", () => {
	const failed = (code: string, said: string | null) =>
		signInFailure(new ApiError(502, code, "Fixed text.", null, said));
	expect(failed("source_unreachable", "192.168.0.1 is a private address")).toBe(
		"The site can't be opened (192.168.0.1 is a private address).",
	);
	expect(failed("source_unreachable", null)).toBe("The site can't be opened.");
	expect(failed("unsupported_url", null)).toBe(
		"Type a site's address, such as example.com or https://example.com/login.",
	);
	expect(failed("browser_busy", null)).toBe("Fixed text.");
	expect(signInFailure(new Error("x"))).toBe(
		"Something went wrong. Try again.",
	);
});
