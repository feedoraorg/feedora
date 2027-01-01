// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import { type Notes, paragraphs, split, type TextNode } from "./paragraphs";

type Fake = TextNode & { name: string };

/** An element named `name` holding `children`; a string is a text node. */
function el(
	name: string,
	children: (Fake | string)[] = [],
	attributes: Record<string, string> = {},
): Fake {
	const nodes = children.map((child) =>
		typeof child === "string" ? text(child) : child,
	);
	return {
		name,
		nodeType: 1,
		nodeName: name.toUpperCase(),
		textContent: nodes.map((node) => node.textContent).join(""),
		childNodes: nodes,
		getAttribute: (key) => attributes[key] ?? null,
	};
}

function text(value: string): Fake {
	return {
		name: "#text",
		nodeType: 3,
		nodeName: "#text",
		textContent: value,
		childNodes: [],
	};
}

const NOTES: Notes = { code: "Code.", table: "Table.", caption: "Caption." };

function read(root: Fake) {
	return paragraphs(root, NOTES).map(({ element, parts }) => [
		element.name,
		parts.join(" | "),
	]);
}

test("reads each paragraph, heading and list item once, in order", () => {
	const root = el("div", [
		el("h2", ["A ", el("em", ["title"])]),
		el("p", ["First  paragraph,\n with ", el("a", ["a link"]), "."]),
		el("ul", [el("li", ["One"]), el("li", ["Two"])]),
		el("blockquote", [el("p", ["Quoted."])]),
	]);
	expect(read(root)).toEqual([
		["h2", "A title"],
		["p", "First paragraph, with a link."],
		["li", "One"],
		["li", "Two"],
		["p", "Quoted."],
	]);
});

test("says a short note for code, tables and captions instead of their text", () => {
	const root = el("div", [
		el("p", ["Before."]),
		el("pre", [el("code", ["const a = 1;"]), el("button", ["Copy"])]),
		el("table", [el("tr", [el("td", ["1"])])]),
		el("figure", [el("img"), el("figcaption", ["A photo."])]),
	]);
	expect(read(root)).toEqual([
		["p", "Before."],
		["pre", "Code."],
		["table", "Table."],
		["figcaption", "Caption."],
	]);
});

test("skips buttons, images, what is hidden from assistive technology and what is unspoken", () => {
	const root = el("div", [
		el("p", [
			"Text",
			el("button", ["Open image"]),
			el("span", [" hidden"], { "aria-hidden": "true" }),
			".",
		]),
		el("p", [el("img")]),
		// What the app writes around the model's text, as a digest's footer.
		el("p", ["Le Monde · Read article"], { "data-unspoken": "" }),
	]);
	expect(read(root)).toEqual([["p", "Text."]]);
});

test("skips a link that is only a moment, as a transcript's paragraphs start with", () => {
	const root = el("div", [
		el("p", [el("a", ["0:42"]), " Welcome back."]),
		el("p", [el("a", ["1:02:05"]), " Later on."]),
		// A link that says more than a moment is read.
		el("p", ["See ", el("a", ["0:42 in the video"]), "."]),
		// A moment in the text is read.
		el("p", ["At 3:15 it starts."]),
	]);
	expect(read(root)).toEqual([
		["p", "Welcome back."],
		["p", "Later on."],
		["p", "See 0:42 in the video."],
		["p", "At 3:15 it starts."],
	]);
});

test("keeps a list item's own text apart from its nested list", () => {
	const root = el("ul", [
		el("li", ["Parent", el("ul", [el("li", ["Child"])]), "after"]),
	]);
	expect(read(root)).toEqual([
		["li", "Parent"],
		["li", "Child"],
		["li", "after"],
	]);
});

test("reads plain text with no paragraphs as one", () => {
	expect(read(el("div", ["Just text."]))).toEqual([["div", "Just text."]]);
	expect(read(el("div", ["  "]))).toEqual([]);
});

test("cuts a long paragraph between sentences, and a long sentence between words", () => {
	const sentence = `Word ${"word ".repeat(19).trim()}.`;
	const long = Array.from({ length: 4 }, () => sentence).join(" ");
	const parts = split(long, "en");
	expect(parts.length).toBeGreaterThan(1);
	expect(parts.join(" ")).toBe(long);
	for (const part of parts) {
		expect(part.length).toBeLessThanOrEqual(200);
		expect(part.endsWith(".")).toBe(true);
	}
	expect(split("Short. Text.", "en")).toEqual(["Short. Text."]);

	const one = `Word ${"word ".repeat(80).trim()}.`;
	const cut = split(one, "en");
	expect(cut.length).toBe(3);
	expect(cut.join(" ")).toBe(one);
	for (const part of cut) expect(part.length).toBeLessThanOrEqual(200);
});

test("cuts Chinese and Japanese, slower to say and without spaces, sooner", () => {
	const sentence = "新聞によると、東京の会社は来年から新しい電車を走らせます。";
	const parts = split(sentence.repeat(6), "ja");
	expect(parts.join("")).toBe(sentence.repeat(6));
	for (const part of parts) {
		expect(part.length).toBeLessThanOrEqual(66);
		expect(part.endsWith("。")).toBe(true);
	}
	// One sentence, cut between its words.
	const long = "東京の会社と".repeat(40);
	const cut = split(long, "ja");
	expect(cut.join("")).toBe(long);
	for (const part of cut) expect(part.length).toBeLessThanOrEqual(66);
});

test("keeps the words on either side of a line break apart", () => {
	const root = el("p", ["line one", el("br"), "line two"]);
	expect(read(el("div", [root]))).toEqual([["p", "line one line two"]]);
});
