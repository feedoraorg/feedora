// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page } from "@playwright/test";
import type { Item, OfflineRow, Source } from "../src/lib/apiTypes";

import { serveStatus, status } from "./status";

// A server with articles to keep for offline reading.

/** Turns offline reading on before the page loads. */
export const turnOn = (page: Page) =>
	page.addInitScript(() => localStorage.setItem("feedora.offline", "on"));

/** The rows' source. */
export const SOURCE: Source = {
	id: 1,
	kind: "rss",
	url: "https://feedora.example.com/feed/1",
	title: "LWN",
	feed_title: "LWN",
	custom_title: null,
	text_from: "page",
	status: "active",
	unread: 0,
	error_since: null,
	last_error: null,
	last_new_at: null,
	fetched: true,
	icon_url: null,
	rules: null,
	text_choice: true,
	category_id: null,
	in_stream: true,
	auto_summaries: false,
	turned_off: false,
	login_refused: false,
};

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

/** `count` articles, the first the newest, of a list the device keeps whole. */
export const someRows = (count: number) =>
	Array.from({ length: count }, (_, n) => offlineRow(count - n));

/** Serves and keeps `rows`, in a page opened on the Stream, where `unread`
    articles are. */
export async function keep(
	page: Page,
	rows: OfflineRow[],
	unread = rows.filter(({ read }) => !read).length,
) {
	const counts = status().unread;
	await serveStatus(
		page,
		{ unread: { ...counts, stream: unread }, newest: "newest-1" },
		[SOURCE],
		{
			items: rows.slice(0, 50),
			next_cursor: null,
			newest: "newest-1",
		},
	);
	await page.route(/\/api\/items\/\d+$/, (route) => {
		const id = Number(/\d+$/.exec(route.request().url())?.[0]);
		const row = rows.find((row) => row.id === id);
		return row ? route.fulfill({ json: articleOf(row) }) : route.fallback();
	});
	await page.route(/\/api\/items\/\d+\/state$/, (route) =>
		route.fulfill({
			json: { read: true, starred: false, picked: false, feedback: null },
		}),
	);
	await serveLibrary(page, rows);
	await turnOn(page);
	await page.goto("/");
	await expect
		.poll(async () => (await libraryFacts(page))?.articles)
		.toBe(rows.length);
}

const isApi = (url: URL) => url.pathname.startsWith("/api/");
/** The mark at the top of the sidebar, in its drawer on a phone. */
export const mark = (page: Page) =>
	page.getByRole("button", { name: "Offline", exact: true });
/** Said to screen readers, and by a badge where the sidebar doesn't show. */
export const said = (page: Page) =>
	page.getByRole("status", { name: "Connection and updates" });

export async function showSidebar(page: Page) {
	const show = page.getByRole("button", { name: "Show sidebar" });
	if (await show.isVisible()) await show.click();
}
export const rowLink = (page: Page, id: number) =>
	page.locator(`li[data-id="${id}"]`).getByRole("link").first();

/** Feedora can't be reached, or never answers. Returns its way back. */
export async function goAway(page: Page, { isSilent = false } = {}) {
	const handler = (route: { abort: () => Promise<void> }) =>
		isSilent ? undefined : route.abort();
	await page.route(isApi, handler);
	return () => page.unroute(isApi, handler);
}

/** How many changes the device keeps that wait for an answer. */
export const waiting = (page: Page) =>
	page.evaluate(
		() =>
			new Promise<number>((resolve) => {
				const opening = indexedDB.open("feedora");
				opening.onsuccess = () => {
					const db = opening.result;
					const changes = db.transaction("changes").objectStore("changes");
					const reading = changes.getAll();
					reading.onsuccess = () => {
						db.close();
						resolve(reading.result.filter((c) => !("answer" in c)).length);
					};
				};
			}),
	);
