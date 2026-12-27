// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import { ITEMS_KEY } from "../list/items";
import {
	isSearchable,
	MAX_QUERY,
	NO_FILTERS,
	searchKey,
	searchQuery,
} from "./search";

const NOW = Date.parse("2026-11-06T12:00:00Z");

test("only words of letters or digits are searched", () => {
	for (const q of [
		"a",
		"é",
		"2026",
		"élysée -macron",
		'"open source',
		"日本",
	]) {
		expect(isSearchable(q), q).toBe(true);
	}
	for (const q of ["", "  ", '"', "-", "--", "*", "()", "_"]) {
		expect(isSearchable(q), q).toBe(false);
	}
});

test("the default filters add nothing to the query", () => {
	expect(searchQuery("rust ", NO_FILTERS, NOW)).toEqual({
		q: "rust ",
		order: undefined,
		source: undefined,
		starred: undefined,
		since: undefined,
	});
});

test("filters become the API's parameters", () => {
	const query = searchQuery(
		"rust",
		{ order: "latest", source: 12, starred: true, date: "week" },
		NOW,
	);
	expect(query).toEqual({
		q: "rust",
		order: "latest",
		source: 12,
		starred: true,
		since: "2026-10-30T12:00:00.000Z",
	});
});

test("each date range counts back from now", () => {
	const since = (date: "day" | "month" | "year") =>
		searchQuery("a", { ...NO_FILTERS, date }, NOW).since;
	expect(since("day")).toBe("2026-11-05T12:00:00.000Z");
	expect(since("month")).toBe("2026-10-07T12:00:00.000Z");
	expect(since("year")).toBe("2025-11-06T12:00:00.000Z");
});

test("a search's results are a list, one per query and filters", () => {
	const key = searchKey("rust", NO_FILTERS);
	expect(key[0]).toBe(ITEMS_KEY[0]);
	expect(key).not.toEqual(searchKey("rust ", NO_FILTERS));
	expect(key).not.toEqual(searchKey("rust", { ...NO_FILTERS, starred: true }));
});

test("a query longer than the API takes is cut", () => {
	const q = "é".repeat(MAX_QUERY + 20);
	expect(searchQuery(q, NO_FILTERS, NOW).q).toBe("é".repeat(MAX_QUERY));
});
