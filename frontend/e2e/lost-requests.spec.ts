// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import type { Highlight, Item, ItemRow } from "../src/lib/apiTypes";
import { goOffline, goOnline } from "./offline";
import { settled } from "./settled";
import { DEFAULT_SETTINGS, serveStatus } from "./status";

// What the page does when a request, or only its answer, is lost while
// Feedora answers the next ones, and when a page opens without a network.

const LOST = "The connection was lost: the change may not have been made.";
const BANNER = "Can't reach Feedora";

const ROW: ItemRow = {
	id: 1,
	title: "The kernel saves energy",
	url: "https://feedora.example.com/1",
	sources: [{ id: 1, title: "LWN" }],
	published_at: null,
	first_seen_at: "2026-11-03T09:45:00Z",
	listed_at: "2026-11-03T09:30:00Z",
	read: true,
	starred: false,
	picked: false,
	label: null,
	story_others: 0,
	picture: null,
};

const HIGHLIGHT: Highlight = {
	id: 5,
	item_id: 1,
	quote: "new driver",
	prefix: "",
	suffix: "",
	start: 2,
	note: null,
	created_at: "2026-12-13T10:00:00Z",
};

/** Serves two articles, whose state `item` holds and the test changes. */
async function serve(page: Page, fields: Partial<Item> = {}) {
	const item: Item = {
		...ROW,
		author: null,
		sources: [{ id: 1, title: "LWN", comments_url: null, comments_site: null }],
		text: "A new driver arrives in this release.",
		content_from: "page",
		text_removed: false,
		page_blocked: null,
		has_feed_text: false,
		own_text: false,
		media: null,
		lang: "en",
		expected_seconds: 60,
		feedback: null,
		summary: null,
		has_discussion: false,
		discussion_summary: null,
		translations: [],
		story: [],
		topics: [],
		highlights: [],
		...fields,
	};
	await serveStatus(page, {}, [], {
		items: [ROW, { ...ROW, id: 2, title: "Another article" }],
		next_cursor: null,
		newest: "newest-1",
	});
	await page.route(/\/api\/items\/\d+$/, (route) => {
		const id = Number(route.request().url().split("/").at(-1));
		return route.fulfill({
			json: { ...item, id, title: id === 1 ? ROW.title : "Another article" },
		});
	});
	return item;
}

const star = (page: Page) =>
	page
		.getByRole("region", { name: "Article", exact: true })
		.getByRole("button", { name: "Star", exact: true });

test("a change that alone was lost is said, unless it was made", async ({
	page,
}) => {
	const item = await serve(page);
	let puts = 0;
	let isMade = false;
	await page.route("/api/items/1/state", (route) => {
		puts++;
		if (isMade) item.starred = true;
		return route.abort();
	});
	await page.goto("/item/1");
	await star(page).click();
	await expect(page.getByText("Couldn't save the change.")).toBeVisible();
	await expect(star(page)).toHaveAttribute("aria-pressed", "false");
	await expect(page.getByText(BANNER)).toHaveCount(0);

	// Only the answer is lost: the star shows as Feedora has it, and the
	// change is not sent again.
	await page.reload();
	await expect(star(page)).toHaveAttribute("aria-pressed", "false");
	isMade = true;
	const readAgain = page.waitForResponse("/api/items/1");
	await star(page).click();
	await (await readAgain).finished();
	await settled(page);
	await expect(star(page)).toHaveAttribute("aria-pressed", "true");
	await expect(page.getByText("Couldn't save the change.")).toHaveCount(0);
	expect(puts).toBe(2);
});

test("a setting whose answer was lost shows as Feedora has it", async ({
	page,
}) => {
	await serve(page);
	let pictures = true;
	await page.route("/api/settings", (route) => {
		if (route.request().method() !== "PATCH")
			return route.fulfill({
				json: { ...DEFAULT_SETTINGS, article_pictures: pictures },
			});
		pictures = false;
		return route.abort();
	});
	await page.goto("/settings#appearance");
	const pictured = page.getByRole("switch", { name: "Article pictures" });
	await expect(pictured).toBeChecked();
	await page.locator("label", { has: pictured }).click();
	await expect(page.getByText(LOST)).toBeVisible();
	await expect(pictured).not.toBeChecked();
});

test("without a network, an article not loaded yet shows the banner, then opens", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, "the list stays beside the article");
	await serve(page);
	await page.goto("/item/1");
	await expect(star(page)).toBeVisible();
	await goOffline(page);
	await page.getByRole("link", { name: "Another article" }).click();
	await expect(page.getByText(BANNER)).toBeVisible();
	await goOnline(page);
	await expect(
		page.getByRole("heading", { name: "Another article" }),
	).toBeVisible();
});

test("a search that can't be sent doesn't keep the earlier one's results", async ({
	page,
}) => {
	await serve(page);
	let isBroken = false;
	await page.route(
		(url) => url.pathname === "/api/search",
		(route) => {
			const q = new URL(route.request().url()).searchParams.get("q");
			if (isBroken) return route.abort();
			return route.fulfill({
				json: {
					items: q === "kernel" ? [{ ...ROW, snippet: [] }] : [],
					next_cursor: null,
				},
			});
		},
	);
	await page.goto("/search?q=kernel");
	const row = page.getByRole("link", { name: ROW.title });
	await expect(row).toBeVisible();
	const search = async (q: string) => {
		await page.evaluate((to) => {
			history.pushState(null, "", `/search?q=${to}`);
			dispatchEvent(new PopStateEvent("popstate"));
		}, q);
	};

	await goOffline(page);
	await search("compiler");
	await expect(page.getByText(BANNER)).toBeVisible();
	await expect(row).toHaveCount(0);
	await goOnline(page);
	await expect(page.getByText("No articles match.")).toBeVisible();

	// The search alone fails, behind a status that answers.
	await search("kernel");
	await expect(row).toBeVisible();
	isBroken = true;
	await search("driver");
	await expect(page.getByText("Feedora can't be reached.")).toBeVisible();
	await expect(row).toHaveCount(0);
});

test("highlights that couldn't load are said where there are some", async ({
	page,
}) => {
	const item = await serve(page);
	await page.route(/HighlightLayer.*\.js$/, (route) => route.abort());
	const toast = page.getByText("The highlights couldn't load.");
	await page.goto("/item/1");
	await expect(star(page)).toBeVisible();
	await page.waitForTimeout(300);
	await expect(toast).toHaveCount(0);
	item.highlights = [HIGHLIGHT];
	await page.reload();
	await expect(toast).toBeVisible();
	await page.unroute(/HighlightLayer.*\.js$/);
	await Promise.all([
		page.waitForEvent("load"),
		page.getByRole("button", { name: "Reload" }).click(),
	]);
	await expect
		.poll(() =>
			page.evaluate(() => CSS.highlights.get("feedora-highlight")?.size),
		)
		.toBe(1);
});
