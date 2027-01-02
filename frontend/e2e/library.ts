// SPDX-License-Identifier: AGPL-3.0-only

import type { Page } from "@playwright/test";
import type { Item, OfflineRow } from "../src/lib/apiTypes";

// A server with articles to keep for offline reading.

/** Turns offline reading on before the page loads. */
export const turnOn = (page: Page) =>
	page.addInitScript(() => localStorage.setItem("feedora.offline", "on"));

export function offlineRow(
	id: number,
	fields: Partial<OfflineRow> = {},
): OfflineRow {
	return {
		id,
		title: `Article ${id}`,
		url: `https://feedora.example.com/${id}`,
		sources: [{ id: 1, title: "LWN" }],
		published_at: null,
		first_seen_at: "2026-11-03T09:45:00Z",
		// The highest id is the newest.
		listed_at: new Date(Date.UTC(2026, 10, 3, 0, id)).toISOString(),
		read: false,
		starred: false,
		picked: false,
		label: null,
		story_others: 0,
		picture: null,
		lang: "en",
		story: id,
		score: null,
		topics: [],
		feedback: null,
		starred_at: null,
		picked_at: null,
		version: "1",
		...fields,
	};
}

export function articleOf(row: OfflineRow, fields: Partial<Item> = {}): Item {
	return {
		id: row.id,
		title: row.title,
		url: row.url,
		published_at: row.published_at,
		first_seen_at: row.first_seen_at,
		listed_at: row.listed_at,
		read: row.read,
		starred: row.starred,
		picked: row.picked,
		feedback: row.feedback,
		author: null,
		sources: row.sources.map((source) => ({
			...source,
			comments_url: null,
			comments_site: null,
		})),
		text: `The text of article ${row.id}, version ${row.version}.`,
		content_from: "page",
		text_removed: false,
		page_blocked: null,
		has_feed_text: false,
		own_text: false,
		media: null,
		lang: "en",
		expected_seconds: 60,
		summary: null,
		has_discussion: false,
		discussion_summary: null,
		translations: [],
		story: [],
		topics: [],
		highlights: [],
		...fields,
	};
}

/** Serves `rows`, which the test may change, newest first. Returns the ids
    each request for articles asked for. */
export async function serveLibrary(page: Page, rows: OfflineRow[]) {
	const asked: number[][] = [];
	await page.route("/api/offline", (route) =>
		route.fulfill({ json: { items: rows, newest: "newest-1" } }),
	);
	await page.route("/api/offline/articles?*", (route) => {
		const ids = new URL(route.request().url()).searchParams.get("ids") ?? "";
		const wanted = ids.split(",").map(Number);
		asked.push(wanted);
		const items = wanted.flatMap((id) => {
			const row = rows.find((row) => row.id === id);
			return row ? [articleOf(row)] : [];
		});
		return route.fulfill({ json: { items } });
	});
	return asked;
}

/** What the page's library says it holds, once it has. */
export const libraryFacts = (page: Page) =>
	page.evaluate(() =>
		JSON.parse(localStorage.getItem("feedora.library") ?? "null"),
	);
