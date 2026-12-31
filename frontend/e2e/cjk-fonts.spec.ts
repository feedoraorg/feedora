// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import type { Item, ItemRow, Source } from "../src/lib/apiTypes";
import { serveStatus } from "./status";

// The CJK fonts' CSS files (src/styles/cjk/) and font slices, as built.
const CJK_FILE =
	/\/assets\/(?:(?:ja|ko|zh-Hans|zh-Hant)-[\w-]+\.css|noto-sans-(?:jp|kr|sc|tc)-[\w-]+\.woff2)$/;

// With no source, the app shows its first launch instead of the list.
const SOURCES: Source[] = [
	{
		id: 1,
		kind: "rss",
		url: "https://feedora.example.com/feed",
		title: "Feed",
		feed_title: "Feed",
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
	},
];

function row(id: number, title: string): ItemRow {
	return {
		id,
		title,
		url: `https://feedora.example.com/${id}`,
		sources: [{ id: 1, title: "Feed" }],
		published_at: null,
		first_seen_at: new Date().toISOString(),
		listed_at: new Date().toISOString(),
		read: false,
		starred: false,
		picked: false,
		label: null,
		story_others: 0,
		picture: null,
	};
}

const ENGLISH = [
	row(1, "A formal model of HTTP caching semantics"),
	row(2, "Le noyau Linux 6.18 améliore la gestion de l'énergie"),
];

/** Serves the list of `rows`, and records the CJK files the page fetches. */
async function serveList(page: Page, rows: ItemRow[]) {
	await serveStatus(page, {}, SOURCES, {
		items: rows,
		next_cursor: null,
		newest: "newest-1",
	});
	const fetched: string[] = [];
	page.on("requestfinished", (request) => {
		const path = new URL(request.url()).pathname;
		if (CJK_FILE.test(path)) fetched.push(path.replace(/^\/assets\//, ""));
	});
	return fetched;
}

/** The web font families with a loaded face, once the page's fonts are in.
    The fallback faces (styles/fonts.css) are the machine's own fonts, loaded
    only where it has them: they are left out. */
async function loadedFamilies(page: Page): Promise<string[]> {
	await page.waitForLoadState("networkidle");
	return page.evaluate(async () => {
		await document.fonts.ready;
		const families = [...document.fonts]
			.filter((face) => face.status === "loaded")
			.map((face) => face.family.replaceAll('"', ""))
			.filter((family) => !family.startsWith("Noto Sans Fallback "));
		return [...new Set(families)].sort();
	});
}

function rows(page: Page) {
	return page.getByRole("region", { name: "Articles" }).getByRole("listitem");
}

test("an English list fetches no CJK file", async ({ page }) => {
	const fetched = await serveList(page, ENGLISH);
	await page.goto("/");
	await expect(rows(page)).toHaveCount(2);
	expect(await loadedFamilies(page)).toEqual(["Noto Sans Variable"]);
	expect(fetched).toEqual([]);
	await expect(page.locator("[data-cjk]")).toHaveCount(0);
});

test("Japanese text fetches only Japanese slices, and loads at startup after", async ({
	page,
}) => {
	let fetched = await serveList(page, [
		...ENGLISH,
		row(3, "東京でオープンソースの会議が開かれた"),
	]);
	await page.goto("/");
	await expect(rows(page).nth(2)).toHaveAttribute("data-cjk", "ja");
	await expect(rows(page).nth(0)).not.toHaveAttribute("data-cjk");
	await expect
		.poll(() => loadedFamilies(page))
		.toEqual(["Noto Sans JP Variable", "Noto Sans Variable"]);
	expect(fetched.length).toBeGreaterThan(1);
	for (const file of fetched) expect(file).toMatch(/^(ja-|noto-sans-jp-)/);
	// The text's few characters need only a few of the 124 slices.
	expect(fetched.filter((file) => file.endsWith(".woff2")).length).toBeLessThan(
		10,
	);

	// The next visit loads the Japanese rules at startup, before any Japanese
	// text, so that cached slices apply to the first paint.
	await page.unrouteAll();
	page.removeAllListeners("requestfinished");
	fetched = await serveList(page, ENGLISH);
	await page.reload();
	await expect(rows(page)).toHaveCount(2);
	await page.waitForLoadState("networkidle");
	expect(fetched).toEqual([expect.stringMatching(/^ja-[\w-]+\.css$/)]);
	expect(
		await page.evaluate(() =>
			[...document.fonts].some((face) => face.family.includes("JP")),
		),
	).toBe(true);
});

test("the reader takes the article's declared language", async ({ page }) => {
	const fetched = await serveList(page, []);
	const article: Item = {
		id: 1,
		title: "開源會議在台北舉行",
		url: "https://feedora.example.com/1",
		author: null,
		published_at: "2026-11-03T09:30:00Z",
		first_seen_at: "2026-11-03T09:45:00Z",
		listed_at: "2026-11-03T09:30:00Z",
		sources: [
			{ id: 1, title: "Feed", comments_url: null, comments_site: null },
		],
		text: "今年的會議討論了新的編譯器。",
		content_from: "page",
		text_removed: false,
		page_blocked: null,
		has_feed_text: false,
		own_text: false,
		media: null,
		lang: "zh-TW",
		expected_seconds: 4,
		read: true,
		starred: false,
		picked: false,
		feedback: null,
		summary: null,
		has_discussion: false,
		discussion_summary: null,
		translations: [],
		story: [],
		topics: [],
		highlights: [],
	};
	await page.route("/api/items/1", (route) => route.fulfill({ json: article }));
	await page.goto("/item/1");
	const shown = page.getByRole("article");
	await expect(shown).toHaveAttribute("data-cjk", "zh-Hant");
	await expect
		.poll(() => loadedFamilies(page))
		.toEqual(["Noto Sans TC Variable", "Noto Sans Variable"]);
	expect(fetched).toContainEqual(
		expect.stringMatching(/^zh-Hant-[\w-]+\.css$/),
	);
	for (const file of fetched) expect(file).toMatch(/^(zh-Hant-|noto-sans-tc-)/);
	expect(
		await shown
			.getByRole("heading", { name: article.title })
			.evaluate((title) => getComputedStyle(title).fontFamily),
	).toMatch(/^"Noto Sans Variable", "Noto Sans TC Variable"/);
});
