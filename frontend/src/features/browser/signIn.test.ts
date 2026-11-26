import { describe, expect, test } from "vitest";
import { keysymOf, keysymsOf, siteOf, timeLeft, viewUrl } from "./signIn";

describe("the keysym of a character", () => {
	test.each([
		["a", 0x61],
		["Z", 0x5a],
		[" ", 0x20],
		["@", 0x40],
		["é", 0xe9],
		["€", 0x10020ac],
		["😀", 0x101f600],
		["\n", 0xff0d],
		["\t", 0xff09],
		["\u0007", null],
		["\u007f", null],
	])("%s", (char, keysym) => {
		expect(keysymOf(char)).toBe(keysym);
	});

	test("a text is typed character by character, a CRLF as one Return", () => {
		expect(keysymsOf("a😀\r\nb\u0000")).toEqual([
			0x61, 0x101f600, 0xff0d, 0x62,
		]);
	});
});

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
