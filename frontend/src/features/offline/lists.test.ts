// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
// Written by the server's own lists: backend/tests/test_offline_lists.py.
import server from "../../../../backend/tests/fixtures/offline_lists.json";
import type {
	ItemState,
	OfflineRow,
	Source,
	StateChange,
} from "../../lib/apiTypes";
import {
	articlesOf,
	countRows,
	type ListQuery,
	listPage,
	neighborsOf,
	withChanges,
} from "./lists";

const rows = server.rows as unknown as OfflineRow[];
const sources = server.sources as unknown as Source[];
const whole = { isWhole: true, now: 0 };

function queryOf(text: string): ListQuery {
	const params = new URLSearchParams(text);
	return {
		view: params.get("view") ?? "stream",
		id: Number(params.get("id")) || null,
		unread: params.get("unread") === "true",
		order: params.get("order") ?? "newest",
		cursor: null,
	};
}

const lists = Object.entries(server.lists);

test.each(lists)("%s lists what the server does", (text, { pages }) => {
	const query = queryOf(text);
	for (const page of pages) {
		const made = listPage(rows, sources, query, whole);
		expect(made?.items.map(({ id }) => id)).toEqual(page.ids);
		expect(made?.next_cursor).toBe(page.next_cursor);
		query.cursor = page.next_cursor;
	}
});

test.each(lists)("%s has the server's neighbors", (text, { neighbors }) => {
	for (const [id, around] of Object.entries(neighbors)) {
		const article = rows.find((row) => row.id === Number(id)) as OfflineRow;
		const made = neighborsOf(rows, sources, article, queryOf(text), 0);
		expect([made.previous?.id ?? null, made.next?.id ?? null]).toEqual(around);
	}
});

test("a list of which the device keeps a part goes on with the server", () => {
	const query = queryOf("view=stream&order=newest");
	const part = { isWhole: false, now: 0 };
	let last: string | null = null;
	for (let page = listPage(rows, sources, query, part); page; ) {
		last = page.next_cursor;
		expect(last).not.toBeNull();
		page = listPage(rows, sources, { ...query, cursor: last }, part);
	}
	// The last row's own cursor, past which nothing is kept.
	const ids = server.lists["view=stream&order=newest"].pages.flatMap(
		(page) => page.ids,
	);
	expect(JSON.parse(atob(last ?? ""))[1]).toBe(ids.at(-1));
	expect(listPage([], sources, query, part)).toBeNull();
	expect(listPage([], sources, query, whole)).toEqual({
		items: [],
		next_cursor: null,
	});
});

test("Today holds the last 24 hours, of the sources shown in Stream", () => {
	const now = Date.parse("2026-11-04T10:00:30Z");
	const row = (id: number, listed_at: string, source = 1) =>
		({ id, listed_at, sources: [{ id: source }] }) as OfflineRow;
	const all = [
		row(1, "2026-11-03T10:00:29Z"),
		row(2, "2026-11-03T10:00:30Z"),
		row(3, "2026-11-04T10:00:00Z", 3),
	];
	const today = { view: "today", id: null, unread: false };
	const ids = articlesOf(all, sources, today, now).map(({ id }) => id);
	expect(ids).toEqual([2]);
});

const made = server.changes.map((change, n) => ({
	...change,
	id: `${n}`,
	first_seen_at: "",
	at: Date.parse("2026-11-02T10:00:00Z"),
	state: change.state as StateChange,
	answer: change.answer as ItemState,
}));
const waiting = made.map(({ answer: _, ...change }) => change);

test.each([
	["waiting", waiting],
	["answered for", made],
	["answered for in part", [...made.slice(0, 9), ...waiting.slice(9)]],
])("changes %s leave the articles as the server's", (_, changes) => {
	const states = withChanges(rows, changes).map((row) => [
		row.id,
		[row.read, row.starred, row.picked, row.feedback],
	]);
	expect(Object.fromEntries(states)).toEqual(server.changed);
});

test("the unread rows count as the server's, before and after changes", () => {
	const count = (rows: OfflineRow[], view: string, id: number | null = null) =>
		countRows(rows, sources, { view, id, unread: true }, 0);
	for (const [n, all] of [rows, withChanges(rows, waiting)].entries()) {
		const counts = server.unread[n];
		expect(count(all, "stream")).toBe(counts?.stream);
		for (const [view, key] of [
			["source", "sources"],
			["category", "categories"],
			["topic", "topics"],
		] as const)
			for (const each of counts?.[key] ?? [])
				expect([each.id, count(all, view, each.id)]).toEqual([
					each.id,
					each.count,
				]);
	}
});

test("a change of an article not kept, or gone, changes nothing", () => {
	const [change] = waiting;
	if (!change) throw new Error("no change");
	expect(withChanges(rows, [{ ...change, item_id: 999 }])).toEqual(rows);
	expect(withChanges(rows, [{ ...change, answer: null }])).toEqual(rows);
});
