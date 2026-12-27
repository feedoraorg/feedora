// SPDX-License-Identifier: AGPL-3.0-only

import { readdirSync } from "node:fs";
import { expect, type Page, test } from "@playwright/test";
import type { ItemPage, Trend, Trends } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { DEFAULT_SETTINGS, serveStatus } from "./status";

const NOW = new Date("2026-12-14T09:00:00Z");

const TRENDS: Trends = {
	ready: true,
	trends: [
		{
			id: 4,
			name: "Cloudflare stops serving 1.1.1.1 in Belgium",
			articles: 6,
			sources: 5,
			first_listed_at: "2026-12-14T06:00:00Z",
			new: true,
			unread: true,
		},
		{
			id: 2,
			name: "TeamViewer fixes a remote access flaw",
			articles: 4,
			sources: 3,
			first_listed_at: "2026-12-13T09:00:00Z",
			new: false,
			unread: false,
		},
	],
};

const ROWS: ItemPage = {
	items: [
		{
			id: 9,
			title: "Cloudflare stops serving 1.1.1.1 in Belgium",
			url: "https://feedora.example.com/9",
			sources: [{ id: 1, title: "Le Soir" }],
			published_at: null,
			first_seen_at: "2026-12-14T06:00:00Z",
			listed_at: "2026-12-14T06:00:00Z",
			read: false,
			starred: false,
			picked: false,
			label: null,
			story_others: 4,
			picture: null,
		},
	],
	next_cursor: null,
	newest: "newest-1",
};

async function serve(page: Page, trends: Trends, trend?: Trend) {
	await page.clock.install({ time: NOW });
	const unread = { id: 4, count: 1 };
	await serveStatus(
		page,
		{
			trending: 1,
			unread: {
				stream: 1,
				today: 1,
				sources: [],
				saved: [],
				topics: [],
				categories: [],
				trends: [unread],
			},
		},
		[],
		ROWS,
	);
	await page.route("/api/trends", (route) => route.fulfill({ json: trends }));
	await page.route(/\/api\/trends\/\d+$/, (route) =>
		route.fulfill({
			json: trend ?? { id: 4, name: TRENDS.trends[0]?.name, ended: false },
		}),
	);
	const lists: string[] = [];
	page.on("request", (request) => {
		const url = new URL(request.url());
		if (url.pathname === "/api/items") lists.push(url.search);
	});
	return lists;
}

test("Trending lists the trends, each opening its articles", async ({
	page,
	isMobile,
}) => {
	const lists = await serve(page, TRENDS);
	await page.goto("/");
	if (isMobile)
		await page.getByRole("button", { name: "Show sidebar" }).click();
	const link = page
		.getByRole("navigation", { name: "Sources and views" })
		.getByRole("link", { name: /Trending/ });
	await expect(link).toContainText("1");
	await link.click();
	await expect(page).toHaveURL(/\/trending$/);
	await expect(page.getByRole("heading", { name: "Trending" })).toBeVisible();
	const rows = page.getByRole("main").getByRole("listitem");
	await expect(rows).toHaveCount(2);
	await expect(rows.first()).toContainText(
		"Cloudflare stops serving 1.1.1.1 in Belgium",
	);
	await expect(rows.first()).toContainText("6 articles · 5 sources · 3 hr");
	await expect(rows.first()).toContainText("New");
	await expect(rows.first().getByRole("img", { name: "Unread" })).toBeVisible();
	await expect(rows.nth(1)).not.toContainText("New");
	await expect(rows.nth(1).getByRole("img", { name: "Unread" })).toHaveCount(0);
	await expectAccessibleInBothSchemes(page, { screenshot: "trending" });

	await rows.first().getByRole("link").click();
	await expect(page).toHaveURL(/\/trending\/4$/);
	await expect(
		page.getByRole("heading", {
			name: "Cloudflare stops serving 1.1.1.1 in Belgium",
		}),
	).toBeVisible();
	await expect(page).toHaveTitle(
		"(1) Cloudflare stops serving 1.1.1.1 in Belgium · Feedora",
	);
	await expect.poll(() => lists).toContain("?view=trend&id=4&unread=true");
	await expect(page.getByRole("radio", { name: "Unread" })).toBeChecked();
	await expect(page.getByText("This trend has ended.")).toHaveCount(0);
	await expectAccessibleInBothSchemes(page, { screenshot: "trend" });
	// Back returns to Trending, the browser's or the header's, which is the
	// first button on a phone, in place of the sidebar's.
	await page.goBack();
	await expect(page).toHaveURL(/\/trending$/);
	await rows.first().getByRole("link").click();
	await expect(page).toHaveURL(/\/trending\/4$/);
	const header = page.locator("main header");
	const back = page.getByRole("button", { name: "Back to Trending" });
	if (isMobile) {
		await expect(
			page.getByRole("button", { name: "Show sidebar" }),
		).toBeHidden();
	}
	await expect(header.getByText("Trending", { exact: true })).toBeVisible();
	await back.click();
	await expect(page).toHaveURL(/\/trending$/);
	// Not a step to go back over: Back leaves Trending.
	await page.goBack();
	await expect(page).toHaveURL("/");
});

test("Trending is a list: its rows as wide as a list's, and j, k and o", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, "keys and widths on a wide screen");
	await page.setViewportSize({ width: 1600, height: 800 });
	await serve(page, TRENDS);
	await page.goto("/trending");
	const rows = page.getByRole("region", { name: "Trending" }).getByRole("link");
	await expect(rows).toHaveCount(2);
	// The whole content area beside the 240 px sidebar, as a list with
	// nothing open.
	expect((await rows.first().boundingBox())?.width).toBe(1360);
	await page.keyboard.press("j");
	await expect(rows.first()).toBeFocused();
	await page.keyboard.press("j");
	await expect(rows.nth(1)).toBeFocused();
	await page.keyboard.press("k");
	await expect(rows.first()).toBeFocused();
	await page.keyboard.press("o");
	await expect(page).toHaveURL(/\/trending\/4$/);
});

test("an ended trend's list says so", async ({ page }) => {
	await serve(page, TRENDS, { id: 7, name: "An old trend", ended: true });
	await page.goto("/trending/7");
	await expect(
		page.getByRole("heading", { name: "An old trend" }),
	).toBeVisible();
	await expect(page.getByText("This trend has ended.")).toBeVisible();
});

test("the address of a trend that no longer exists says so at once", async ({
	page,
}) => {
	await serve(page, TRENDS);
	const asked: string[] = [];
	await page.route(
		(url) => /^\/api\/(items|trends\/99)$/.test(url.pathname),
		(route) => {
			asked.push(new URL(route.request().url()).pathname);
			return route.fulfill({
				status: 404,
				contentType: "application/problem+json",
				json: { code: "not_found", detail: "This trend doesn't exist." },
			});
		},
	);
	await page.goto("/trending/99");
	await expect(page.getByText("This no longer exists.")).toBeVisible();
	await expect(
		page.getByRole("button", { name: "Back to Trending" }),
	).toBeVisible();
	// Asking again wouldn't make it exist.
	expect(asked.sort()).toEqual(["/api/items", "/api/trends/99"]);
});

test("Trending says when nothing trends, or why it can't", async ({ page }) => {
	await serve(page, { ready: true, trends: [] });
	await page.goto("/trending");
	await expect(
		page.getByText("Nothing is trending across your sources right now."),
	).toBeVisible();
	await page.route("/api/trends", (route) =>
		route.fulfill({ json: { ready: false, trends: [] } }),
	);
	await page.reload();
	await expect(
		page.getByText("Trending needs the local AI model."),
	).toBeVisible();
	await page.getByRole("link", { name: "System page" }).click();
	await expect(page).toHaveURL("/system");
});

test("a trend's header fits a small phone in every language", async ({
	page,
	isMobile,
}) => {
	test.skip(!isMobile, "a phone's header");
	test.setTimeout(90_000);
	await serve(page, TRENDS);
	let language = "en";
	await page.route("/api/settings", (route) =>
		route.fulfill({
			json: { ...DEFAULT_SETTINGS, interface_language: language },
		}),
	);
	const catalogs = readdirSync("src/locales").filter((file) =>
		file.endsWith(".json"),
	);
	expect(catalogs.length).toBeGreaterThan(1);
	for (const file of catalogs) {
		language = file.replace(".json", "");
		await page.setViewportSize({ width: 360, height: 740 });
		await page.goto("/trending/4");
		await expect(page.locator("html")).toHaveAttribute("lang", language);
		await expect(page.locator("main h1")).toBeVisible();
		// 320 px is also a page zoomed to 400%.
		for (const width of [360, 320]) {
			await page.setViewportSize({ width, height: 740 });
			const more = await page
				.locator("main header button")
				.last()
				.boundingBox();
			const left = more?.x ?? 0;
			const isRightToLeft = language === "ar";
			const space = isRightToLeft ? left : width - left - (more?.width ?? 0);
			// ⋯, the last button, ends 8 px from the edge (product §5, Bars).
			if (width === 360) expect(space, language).toBeCloseTo(8, 0);
			else expect(space, language).toBeGreaterThanOrEqual(0);
		}
	}
});
