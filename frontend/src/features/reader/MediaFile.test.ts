// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import { audioDetails } from "./MediaFile";
import { httpsUrl } from "./mediaUrl";

test("a file's address is played over https, and only a web address", () => {
	expect(httpsUrl("http://cdn.example.com/a.mp3")).toBe(
		"https://cdn.example.com/a.mp3",
	);
	expect(httpsUrl("https://cdn.example.com/a b.mp3")).toBe(
		"https://cdn.example.com/a%20b.mp3",
	);
	expect(httpsUrl("javascript:alert(1)")).toBeNull();
	expect(httpsUrl("data:audio/mpeg;base64,AA")).toBeNull();
	expect(httpsUrl("not a url")).toBeNull();
});

test("an audio file shows its length, format and host", () => {
	const url = "https://www.cdn.example.com/a.mp3";
	expect(audioDetails({ url, type: "audio/mpeg", seconds: 3723 }, url)).toBe(
		"1:02:03 · MP3 · cdn.example.com",
	);
	// Without a length; a format without a known name shows its subtype.
	expect(
		audioDetails({ url, type: "audio/x-ms-wma", seconds: null }, url),
	).toBe("X-MS-WMA · cdn.example.com");
});
