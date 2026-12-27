// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import type { HiddenItem, Rule } from "../../lib/apiTypes";
import {
	daysOf,
	hiddenBy,
	hiddenCountLabel,
	MAX_DAYS,
	scopeChips,
	scopeChoices,
	withoutItem,
	withScope,
} from "./filters";

const RULES: Rule[] = [
	{
		id: 1,
		kind: "max_age",
		params: { days: 14 },
		scope: { kinds: [], sources: [] },
		enabled: true,
		hidden: 2,
	},
	{
		id: 4,
		kind: "domain",
		params: { domains: ["youtube.com"] },
		scope: { kinds: ["hn"], sources: [] },
		enabled: true,
		hidden: 1,
	},
];

function item(id: number): HiddenItem {
	return {
		id,
		title: `Article ${id}`,
		url: `https://feedora.example.com/${id}`,
		sources: [],
		hidden_at: "2026-11-05T10:00:00Z",
		rule_id: 1,
	};
}

test("names the rule that hid an article", () => {
	expect(hiddenBy(1, RULES)).toBe("Too old when first seen");
	expect(hiddenBy(4, RULES)).toBe("Blocked domains");
});

test("names a deleted rule as such", () => {
	expect(hiddenBy(null, RULES)).toBe("A deleted rule");
	expect(hiddenBy(null, undefined)).toBe("A deleted rule");
	// Deleted since the rules loaded.
	expect(hiddenBy(7, RULES)).toBe("A deleted rule");
});

test("names no rule while the rules load", () => {
	expect(hiddenBy(1, undefined)).toBeNull();
});

test("takes a restored article out of the loaded pages and the count", () => {
	const first = { items: [item(5), item(4)], next_cursor: "a", total: 3 };
	const second = { items: [item(3)], next_cursor: null, total: 3 };
	const data = { pages: [first, second], pageParams: [null, "a"] };
	const left = withoutItem(data, 4);
	expect(left.pages.map((page) => page.items.map((i) => i.id))).toEqual([
		[5],
		[3],
	]);
	// Every page counts one fewer: "2 of 2", not "2 of 3".
	expect(left.pages.map((page) => page.total)).toEqual([2, 2]);
	expect(left.pages[0]?.next_cursor).toBe("a");
	expect(left.pageParams).toBe(data.pageParams);
});

test("leaves the count as it is for an article not loaded", () => {
	const page = { items: [item(5)], next_cursor: null, total: 1 };
	const data = { pages: [page], pageParams: [null] };
	expect(withoutItem(data, 4).pages[0]).toBe(page);
});

const SOURCES = [
	{ id: 2, title: "Le Monde" },
	{ id: 3, title: "Korben" },
];

test("reads a whole number of days the API takes", () => {
	expect(daysOf("14")).toBe(14);
	expect(daysOf(" 30 ")).toBe(30);
	expect(daysOf(String(MAX_DAYS))).toBe(MAX_DAYS);
	for (const typed of ["", "0", "-1", "1.5", "1e2", "3651", "14 days"]) {
		expect(daysOf(typed)).toBeNull();
	}
});

test("counts what a rule hid", () => {
	expect(hiddenCountLabel(0)).toBe("Hid no article in the last 30 days.");
	expect(hiddenCountLabel(1)).toBe("Hid 1 article in the last 30 days.");
	expect(hiddenCountLabel(12)).toBe("Hid 12 articles in the last 30 days.");
});

test("shows a scope's kinds, then its sources, a deleted one named so", () => {
	expect(scopeChips({ kinds: ["hn"], sources: [3, 9] }, SOURCES)).toEqual([
		{ id: "kind:hn", label: "Every Hacker News source" },
		{ id: "source:3", label: "Korben" },
		{ id: "source:9", label: "A deleted source" },
	]);
	expect(scopeChips({ kinds: [], sources: [] }, SOURCES)).toEqual([]);
	// A kind that is no brand's has words of its own.
	expect(scopeChips({ kinds: ["x", "web"], sources: [] }, [])).toEqual([
		{ id: "kind:x", label: "Every X source" },
		{ id: "kind:web", label: "Every web page" },
	]);
});

test("offers what a scope doesn't hold yet", () => {
	expect(
		scopeChoices({ kinds: ["hn"], sources: [3] }, SOURCES).map((o) => o.id),
	).toEqual([
		"kind:rss",
		"kind:youtube",
		"kind:x",
		"kind:facebook",
		"kind:mail",
		"kind:web",
		"source:2",
	]);
});

test("adds and removes a scope entry, once each", () => {
	const scope = { kinds: [], sources: [3] };
	expect(withScope(scope, "kind:rss", true)).toEqual({
		kinds: ["rss"],
		sources: [3],
	});
	expect(withScope(scope, "source:2", true)).toEqual({
		kinds: [],
		sources: [3, 2],
	});
	expect(withScope(scope, "source:3", true)).toEqual(scope);
	expect(withScope(scope, "source:3", false)).toEqual({
		kinds: [],
		sources: [],
	});
});
