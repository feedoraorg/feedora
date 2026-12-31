// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import type { Item, ItemRow } from "../lib/apiTypes";
import { type DemoData, DemoServer } from "./server";

const at = (hour: number) =>
	`2026-12-20T${String(hour).padStart(2, "0")}:00:00Z`;

function row(id: number, read = false, starred = false): ItemRow {
	return {
		id,
		title: `Article ${id}`,
		url: `https://news.example.com/${id}`,
		sources: [{ id: 1, title: "Northwind" }] as ItemRow["sources"],
		published_at: at(id),
		first_seen_at: at(id),
		listed_at: at(id),
		read,
		starred,
		picked: false,
		label: null,
		story_others: 0,
		picture: null,
	};
}

const HIGHLIGHT = { id: 1, item_id: 54, quote: "Tram", note: null };

function item(id: number): Item {
	return {
		...row(id),
		text: `Le vélo électrique numéro ${id}.`,
		feedback: null,
		highlights: id === 54 ? [HIGHLIGHT] : [],
		topics: [],
		// Articles 56 and 54 tell one story.
		story: id === 56 ? [row(54)] : id === 54 ? [row(56)] : [],
	} as unknown as Item;
}

// 60 articles, the newest first; the odd ones read; 3 starred.
const ROWS = Array.from({ length: 60 }, (_, i) =>
	row(60 - i, (60 - i) % 2 === 1, i < 3),
);

function server(store?: Pick<Storage, "getItem" | "setItem">): DemoServer {
	const data: DemoData = {
		answers: {
			"GET /api/status": {
				status: 200,
				json: {
					unread: {
						stream: 30,
						today: 0,
						sources: [{ id: 1, count: 30 }],
						saved: [],
						topics: [],
						categories: [],
						trends: [],
					},
					starred: 3,
					picked: 0,
					highlights: 1,
					new: null,
				},
			},
			"GET /api/settings": {
				status: 200,
				json: { interface_language: "auto", summary_detail: "short" },
			},
			"GET /api/items/7": { status: 200, json: item(7) },
			"GET /api/items/8": { status: 200, json: item(8) },
			"GET /api/items/54": { status: 200, json: item(54) },
			"GET /api/items/56": { status: 200, json: item(56) },
			"GET /api/highlights": {
				status: 200,
				json: {
					highlights: [{ ...HIGHLIGHT, title: "City" }],
					next_cursor: null,
				},
			},
		},
		rows: Object.fromEntries(ROWS.map((r) => [r.id, r])),
		lists: {
			"stream::newest": { ids: ROWS.map((r) => r.id), newest: at(60) },
			"source:1:newest": { ids: ROWS.map((r) => r.id), newest: at(60) },
			"similar:7:": { ids: [8, 60], newest: null, others: { 60: 2 } },
			"starred::newest": {
				ids: ROWS.slice(0, 3).map((r) => r.id),
				newest: null,
			},
		},
	};
	return new DemoServer(data, store);
}

const URL_OF = (path: string) => new URL(path, "https://demo.example.com");

async function call(
	demo: DemoServer,
	method: string,
	path: string,
	body?: unknown,
) {
	const response = demo.handle(method, URL_OF(path), body);
	return {
		status: response.status,
		json: response.status === 204 ? null : await response.json(),
	};
}

test("a list is paged as the server pages it, and Unread leaves out the read", async () => {
	const demo = server();
	const first = await call(demo, "GET", "/api/items?view=stream&order=newest");
	expect(first.json.items).toHaveLength(50);
	expect(first.json.next_cursor).toBe("50");
	const second = await call(
		demo,
		"GET",
		"/api/items?view=stream&order=newest&cursor=50",
	);
	expect([second.json.items.length, second.json.next_cursor]).toEqual([
		10,
		null,
	]);
	const unread = await call(demo, "GET", "/api/items?view=stream&unread=true");
	expect(unread.json.items.map((r: ItemRow) => r.id).slice(0, 3)).toEqual([
		60, 58, 56,
	]);
	expect(unread.json.items.every((r: ItemRow) => !r.read)).toBe(true);
});

test("reading an article changes its row, the article and the counts", async () => {
	const demo = server();
	const state = await call(demo, "PUT", "/api/items/8/state", {
		read: true,
		read_via: "open",
	});
	expect(state.json).toEqual({
		read: true,
		starred: false,
		picked: false,
		feedback: null,
		story_changed: [],
	});
	expect((await call(demo, "GET", "/api/items/8")).json.read).toBe(true);
	const status = await call(demo, "GET", "/api/status?since=abc");
	expect([
		status.json.unread.stream,
		status.json.unread.sources[0].count,
	]).toEqual([29, 29]);
});

test("Mark all as read marks the articles listed up to the time given", async () => {
	const demo = server();
	const marked = await call(demo, "POST", "/api/items/mark-read", {
		view: "stream",
		up_to: at(10),
	});
	expect(marked.json.ids).toEqual([10, 8, 6, 4, 2]);
	expect((await call(demo, "GET", "/api/status")).json.unread.stream).toBe(25);
});

test("a starred article comes first in Starred, an unstarred one leaves", async () => {
	const demo = server();
	await call(demo, "PUT", "/api/items/8/state", { starred: true });
	await call(demo, "PUT", "/api/items/60/state", { starred: false });
	const starred = await call(demo, "GET", "/api/items?view=starred");
	expect(starred.json.items.map((r: ItemRow) => r.id)).toEqual([8, 59, 58]);
	expect((await call(demo, "GET", "/api/status")).json.starred).toBe(3);
});

test("highlights are added, noted and removed on the article", async () => {
	const demo = server();
	const added = await call(demo, "POST", "/api/items/7/highlights", {
		quote: "vélo",
		start: 3,
	});
	expect(added.json).toMatchObject({
		item_id: 7,
		quote: "vélo",
		prefix: "",
		note: null,
	});
	const noted = await call(demo, "PATCH", `/api/highlights/${added.json.id}`, {
		note: "Yes",
	});
	expect(noted.json.note).toBe("Yes");
	expect(
		(await call(demo, "GET", "/api/items/7")).json.highlights,
	).toMatchObject([{ quote: "vélo", note: "Yes" }]);
	expect(
		(await call(demo, "DELETE", `/api/highlights/${added.json.id}`)).status,
	).toBe(204);
	expect((await call(demo, "GET", "/api/items/7")).json.highlights).toEqual([]);
});

test("search finds every word, whatever its accents and case", async () => {
	const demo = server();
	const found = await call(demo, "GET", "/api/search?q=VELO+electrique");
	expect(found.json.items.map((r: ItemRow) => r.id)).toEqual([7, 8, 54, 56]);
	expect(found.json.items[0].snippet).toContainEqual({
		text: "vélo",
		match: true,
	});
	expect((await call(demo, "GET", "/api/search?q=train")).json.items).toEqual(
		[],
	);
});

test("times show in the visitor's time zone", async () => {
	const { timeZone } = Intl.DateTimeFormat().resolvedOptions();
	const demo = server();
	expect((await call(demo, "GET", "/api/status")).json.time_zone).toBe(
		timeZone,
	);
	expect((await call(demo, "GET", "/api/settings")).json.time_zone).toBe(
		timeZone,
	);
});

test("a setting that only changes the page is kept", async () => {
	const stored = new Map<string, string>();
	const store = {
		getItem: (key: string) => stored.get(key) ?? null,
		setItem: (key: string, value: string) => void stored.set(key, value),
	};
	const demo = server(store);
	const kept = { interface_language: "ja", summary_detail: "short" };
	const change = { interface_language: "ja" };
	expect(
		(await call(demo, "PATCH", "/api/settings", change)).json,
	).toMatchObject(kept);
	// Also once the page has loaded again, as after a new language.
	expect(
		(await call(server(store), "GET", "/api/settings")).json,
	).toMatchObject(kept);
});

test("any other change is not available in the demo", async () => {
	const demo = server();
	const refused = await call(demo, "PATCH", "/api/settings", {
		summary_detail: "long",
	});
	expect([refused.status, refused.json.code]).toEqual([403, "demo_read_only"]);
});

test("Previous and Next follow the list, also from an article just read", async () => {
	const demo = server();
	await call(demo, "PUT", "/api/items/8/state", { read: true });
	const around = await call(
		demo,
		"GET",
		"/api/items/8/neighbors?view=stream&unread=true",
	);
	expect(around.json).toEqual({
		previous: { id: 10, title: "Article 10" },
		next: { id: 6, title: "Article 6" },
	});
	const first = await call(
		demo,
		"GET",
		"/api/items/60/neighbors?view=stream&order=newest",
	);
	expect([first.json.previous, first.json.next.id]).toEqual([null, 59]);
});

test("More like this shows the recorded articles with the visitor's marks", async () => {
	const demo = server();
	await call(demo, "PUT", "/api/items/8/state", { read: true });
	const { json } = await call(demo, "GET", "/api/items/7/similar");
	expect(
		json.items.map((r: ItemRow) => [r.id, r.read, r.story_others]),
	).toEqual([
		[8, true, 0],
		[60, false, 2],
	]);
	expect((await call(demo, "GET", "/api/items/8/similar")).status).toBe(404);
});

test("reading an article reads its story, which mark unread gives back", async () => {
	const demo = server();
	const storyOf = async (id: number) =>
		(await call(demo, "GET", `/api/items/${id}`)).json.story[0].read;
	await call(demo, "PUT", "/api/items/56/state", {
		read: true,
		read_via: "open",
	});
	expect(await storyOf(56)).toBe(true);
	const back = await call(demo, "PUT", "/api/items/56/state", { read: false });
	expect(back.json.story_changed).toEqual([54]);
	expect(await storyOf(56)).toBe(false);
});

test("👎 on an unread article reads it", async () => {
	const { json } = await call(server(), "PUT", "/api/items/56/state", {
		feedback: -1,
	});
	expect([json.read, json.feedback, json.story_changed]).toEqual([
		true,
		-1,
		[54],
	]);
});

test("Undo of Mark all as read leaves what was opened since", async () => {
	const demo = server();
	const { json } = await call(demo, "POST", "/api/items/mark-read", {
		view: "stream",
		up_to: at(60),
	});
	await call(demo, "PUT", "/api/items/54/state", {
		read: true,
		read_via: "open",
	});
	const undone = await call(demo, "POST", "/api/items/mark-unread", json);
	expect(json.ids).toHaveLength(30);
	// Not 54, nor 56, of its story.
	expect(undone.json.ids).toHaveLength(28);
	expect(undone.json.ids).not.toContain(56);
});

test("the Highlights view has the visitor's own, and its search", async () => {
	const demo = server();
	const added = await call(demo, "POST", "/api/items/7/highlights", {
		quote: "vélo",
		start: 3,
		note: "Pour l'été",
	});
	const quotes = async (query = "") =>
		(await call(demo, "GET", `/api/highlights${query}`)).json.highlights.map(
			(row: { quote: string; title: string }) => [row.quote, row.title],
		);
	expect(await quotes()).toEqual([
		["vélo", "Article 7"],
		["Tram", "City"],
	]);
	expect(await quotes("?q=ETE+velo")).toEqual([["vélo", "Article 7"]]);
	expect(await quotes("?q=city")).toEqual([["Tram", "City"]]);
	const count = async () =>
		(await call(demo, "GET", "/api/status")).json.highlights;
	expect(await count()).toBe(2);
	await call(demo, "DELETE", `/api/highlights/${added.json.id}`);
	await call(demo, "DELETE", "/api/highlights/1");
	expect(await count()).toBe(0);
});
