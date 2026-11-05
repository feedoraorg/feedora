import { expect, test } from "vitest";
import type { HiddenItem, Rule } from "../../lib/apiTypes";
import {
	daysOf,
	hiddenBy,
	hiddenCountLabel,
	MAX_DAYS,
	withoutItem,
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

test("takes a restored article out of the loaded pages", () => {
	const first = { items: [item(5), item(4)], next_cursor: "a" };
	const second = { items: [item(3)], next_cursor: null };
	const data = { pages: [first, second], pageParams: [null, "a"] };
	const left = withoutItem(data, 4);
	expect(left.pages.map((page) => page.items.map((i) => i.id))).toEqual([
		[5],
		[3],
	]);
	expect(left.pages[0]?.next_cursor).toBe("a");
	// A page without it stays the same object, and so do the cursors.
	expect(left.pages[1]).toBe(second);
	expect(left.pageParams).toBe(data.pageParams);
});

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
