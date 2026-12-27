// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import {
	anchorOf,
	CONTEXT,
	findAnchor,
	indexText,
	MAX_QUOTE,
	positionOf,
} from "./anchor";

test("runs of white space count as one space, across parts too", () => {
	const index = indexText(["One  two\n", "\n three", " ", "four"]);
	expect(index.text).toBe("One two three four");
	// "three" starts at offset 2 of the second part.
	const at = index.text.indexOf("three");
	expect([index.part[at], index.offset[at]]).toEqual([1, 2]);
});

test("a boundary maps to the first character at or after it", () => {
	const index = indexText(["ab  ", "  cd"]);
	expect(index.text).toBe("ab cd");
	expect(positionOf(index, 0, 0)).toBe(0);
	expect(positionOf(index, 0, 2)).toBe(2);
	// Inside the collapsed run: the next character kept.
	expect(positionOf(index, 0, 3)).toBe(3);
	expect(positionOf(index, 1, 2)).toBe(3);
	expect(positionOf(index, 1, 4)).toBe(5);
	expect(positionOf(index, 7, 0)).toBe(5);
});

test("an anchor leaves out the spaces at its ends and keeps its context", () => {
	const text = `${"x".repeat(40)} the quoted words ${"y".repeat(40)}`;
	const index = indexText([text]);
	const start = text.indexOf(" the");
	const anchor = anchorOf(index, start, start + " the quoted words ".length);
	expect(anchor).toEqual({
		quote: "the quoted words",
		prefix: `${"x".repeat(CONTEXT - 1)} `,
		suffix: ` ${"y".repeat(CONTEXT - 1)}`,
		start: start + 1,
	});
});

test("only spaces, or too much text, is no anchor", () => {
	const index = indexText([`a   b${"c".repeat(MAX_QUOTE + 1)}`]);
	expect(anchorOf(index, 1, 2)).toBeNull();
	expect(anchorOf(index, 3, 3 + MAX_QUOTE + 1)).toBeNull();
	expect(anchorOf(index, 3, 3 + MAX_QUOTE)?.quote).toHaveLength(MAX_QUOTE);
});

test("the context never holds half a character", () => {
	const emoji = "😀";
	// The context's 32 code units would start and end inside an emoji.
	const before = `${emoji.repeat(20)}x`;
	const index = indexText([`${before}wordx${emoji.repeat(20)}`]);
	const start = before.length;
	const anchor = anchorOf(index, start, start + 4);
	expect(anchor?.quote).toBe("word");
	expect(anchor?.prefix).toBe(`${emoji.repeat(15)}x`);
	expect(anchor?.suffix).toBe(`x${emoji.repeat(15)}`);
});

test("a quote is found at its place, then by its context, then nearest", () => {
	const text = "The cat sat. A dog ran. The cat sat. The cat ran.";
	const index = indexText([text]);
	const second = text.indexOf("cat", 10);
	const anchor = anchorOf(index, second, second + 3);
	if (!anchor) throw new Error("no anchor");
	expect(findAnchor(index, anchor)).toEqual([second, second + 3]);

	// Text added before it: found again by its context, not its offset.
	const moved = indexText([`Some news first. ${text}`]);
	const shift = "Some news first. ".length;
	expect(findAnchor(moved, anchor)).toEqual([
		second + shift,
		second + 3 + shift,
	]);

	// Without context, the occurrence nearest to its offset.
	const bare = { quote: "cat", prefix: "", suffix: "", start: 39 };
	expect(findAnchor(index, bare)).toEqual([41, 44]);
});

test("a quote no longer in the text is not found", () => {
	const index = indexText(["The text changed entirely."]);
	expect(
		findAnchor(index, { quote: "old words", prefix: "", suffix: "", start: 4 }),
	).toBeNull();
});
