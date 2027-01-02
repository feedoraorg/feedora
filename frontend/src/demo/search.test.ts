// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import { fold, readable } from "../features/search/matches";
import type { Item, ItemRow } from "../lib/apiTypes";
import { Marks } from "./marks";
import { search } from "./search";

const ARTICLES = [
	{
		title: "Harbor ferry",
		text: "The **electric** ferry leaves the old port.",
	},
	{ title: "Old port", text: "A new ferry-boat timetable, twice an hour." },
	{ title: "Garden", text: "Électricité and ferries: the electric old ferry." },
].map(({ title, text }, n) => ({
	id: n + 1,
	title,
	text,
	starred: n === 1,
	listed_at: `2026-12-2${n}T10:00:00Z`,
	sources: [{ id: n + 1, title: "Northwind" }],
	topics: [{ id: 5 + n }],
}));

function find(query: Record<string, string>) {
	const rows = ARTICLES.map((article) => article as unknown as ItemRow);
	return search(
		{ rows: Object.fromEntries(rows.map((row) => [row.id, row])), lists: {} },
		new Marks(),
		new URLSearchParams(query),
		(id) => ARTICLES[id - 1] as unknown as Item,
	).items;
}
const ids = (query: Record<string, string>) => find(query).map(({ id }) => id);

test("words are whole, but the last one while it's typed", () => {
	expect(ids({ q: "electri" }).sort()).toEqual([1, 3]);
	expect(ids({ q: "electri " })).toEqual([]);
	expect(ids({ q: "ferr old" })).toEqual([]);
});

test("phrases match as written, and a minus excludes", () => {
	expect(ids({ q: '"electric ferry"' })).toEqual([1]);
	expect(ids({ q: "ferry boat" })).toEqual([2]);
	expect(ids({ q: "ferry -electric" })).toEqual([2]);
	expect(ids({ q: 'ferry -"old port"' })).toEqual([3]);
	expect(ids({ q: "-ferry" })).toEqual([]);
});

test("the best match comes first, or the newest", () => {
	expect(ids({ q: "ferry " })[0]).toBe(1);
	expect(ids({ q: "ferry ", order: "latest" })).toEqual([3, 2, 1]);
});

test("the filters", () => {
	expect(ids({ q: "ferry", source: "3" })).toEqual([3]);
	expect(ids({ q: "ferry", topic: "6" })).toEqual([2]);
	expect(ids({ q: "ferry", starred: "true" })).toEqual([2]);
	expect(ids({ q: "ferry", since: "2026-12-22T10:00:00Z" })).toEqual([3]);
	expect(ids({ q: "ferry", until: "2026-12-21T10:00:00Z" })).toEqual([1]);
});

test("a snippet marks every match, without Markdown", () => {
	expect(find({ q: "ferry electric" })[0]?.snippet).toEqual([
		{ text: "The ", match: false },
		{ text: "electric", match: true },
		{ text: " ", match: false },
		{ text: "ferry", match: true },
		{ text: " leaves the old port.", match: false },
	]);
	const long = `${"word ".repeat(60)}ferry ${"word ".repeat(60)}`;
	const article = { ...ARTICLES[0], text: long } as unknown as Item & ItemRow;
	const [row] = search(
		{ rows: { 1: { ...article } }, lists: {} },
		new Marks(),
		new URLSearchParams({ q: "ferry" }),
		() => article,
	).items;
	const text = row?.snippet.map((part) => part.text).join("") ?? "";
	expect(text).toMatch(/^…(word )+ferry( word)+…$/);
	expect(text.length).toBeLessThan(210);
});

test("the readable text and its folding", () => {
	expect(
		readable("## Title\n\n- a [link](https://a.example/b) \\# `x`\n| a | b |"),
	).toBe("Title a link # x a b");
	expect(fold("Électricité İ ﬁ")).toHaveLength("Électricité İ ﬁ".length);
	expect(fold("Électricité")).toBe("electricite");
});
