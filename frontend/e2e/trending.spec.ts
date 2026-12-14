import { expect, type Page, test } from "@playwright/test";
import type { ItemPage, Trend, Trends } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { serveStatus } from "./status";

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
	// Back returns to Trending.
	await page.goBack();
	await expect(page).toHaveURL(/\/trending$/);
});

test("an ended trend's list says so", async ({ page }) => {
	await serve(page, TRENDS, { id: 7, name: "An old trend", ended: true });
	await page.goto("/trending/7");
	await expect(
		page.getByRole("heading", { name: "An old trend" }),
	).toBeVisible();
	await expect(page.getByText("This trend has ended.")).toBeVisible();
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
		page.getByText("Trending needs the local AI model (System page)."),
	).toBeVisible();
});
