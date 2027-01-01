// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import { opmlText } from "./opmlText";

function file(encoding: string, name = "Café") {
	return `<?xml version="1.0" encoding="${encoding}"?><opml><body><outline text="${name}" xmlUrl="https://example.com/français"/></body></opml>`;
}

/** `text` with a byte for each character. */
function singleBytes(text: string): Uint8Array {
	return Uint8Array.from(text, (character) => character.charCodeAt(0));
}

function utf16(text: string, littleEndian: boolean): Uint8Array {
	const view = new DataView(new ArrayBuffer(2 * (text.length + 1)));
	view.setUint16(0, 0xfeff, littleEndian);
	for (let i = 0; i < text.length; i++) {
		view.setUint16(2 * (i + 1), text.charCodeAt(i), littleEndian);
	}
	return new Uint8Array(view.buffer);
}

test("UTF-8 is read, with or without its mark", () => {
	const text = file("UTF-8", "Café 東京 �");
	const bytes = new TextEncoder().encode(text);
	expect(opmlText(bytes)).toBe(text);
	expect(opmlText(new Uint8Array([0xef, 0xbb, 0xbf, ...bytes]))).toBe(text);
});

test("UTF-16 is read by its mark", () => {
	const text = file("UTF-16", "東京");
	expect(opmlText(utf16(text, true))).toBe(text);
	expect(opmlText(utf16(text, false))).toBe(text);
});

test.each(["ISO-8859-1", "windows-1252"])("a declared %s is read", (name) => {
	expect(opmlText(singleBytes(file(name)))).toBe(file(name));
});

test.each(["ISO-8859-1", "UTF-16"])("UTF-8 declared as %s is read", (name) => {
	const text = file(name);
	expect(opmlText(new TextEncoder().encode(text))).toBe(text);
});

test.each(["UTF-8", "no-such-encoding"])(
	"bytes that the declared %s can't hold are refused",
	(name) => {
		expect(() => opmlText(singleBytes(file(name)))).toThrow();
	},
);

test("bytes of no declared encoding are refused", () => {
	const text = file("x").replace(/^<\?xml.*?\?>/, "");
	expect(() => opmlText(singleBytes(text))).toThrow();
});
