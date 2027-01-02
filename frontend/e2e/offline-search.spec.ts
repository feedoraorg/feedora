// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import { goAway, keep, offlineRow, rowLink as row, someRows } from "./library";

// Searching the kept articles while Feedora can't be reached
// (features/offline/search.ts). What it finds is checked against the
// server's in features/search/matches.test.ts.

const rows = (page: Page) => page.locator("li[data-id]");
const end = (page: Page) => page.getByText("Older articles need a connection.");

test("the kept articles are searched without Feedora", async ({ page }) => {
	await keep(page, [
		offlineRow(4, { title: "Kernel news", starred: true }),
		...someRows(3),
	]);
	await goAway(page);
	await page.goto("/search?q=article 2");
	await expect(rows(page)).toHaveCount(1);
	await expect(row(page, 2)).toBeVisible();
	await expect(rows(page).locator("mark").first()).toHaveText("article");
	await row(page, 2).click();
	await expect(
		page
			.getByRole("region", { name: "Article", exact: true })
			.getByText("The text of article 2"),
	).toBeVisible();

	await page.goto("/search?q=article");
	await expect(rows(page)).toHaveCount(4);
	await page.getByText("Starred only").click();
	await expect(rows(page)).toHaveCount(1);
	await expect(row(page, 4)).toBeVisible();

	// Every article is kept: there are no others to find.
	await page.goto("/search?q=nothing");
	await expect(page.getByText("No articles match.")).toBeVisible();
	await expect(end(page)).toHaveCount(0);
});

test("a search goes on by itself with what isn't kept", async ({ page }) => {
	await keep(page, someRows(500), 600);
	const comeBack = await goAway(page);
	await page.goto("/search?q=zebra");
	await expect(page.getByText("No articles match.")).toBeVisible();
	await expect(end(page)).toBeVisible();

	await page.goto('/search?q="article 77"');
	await expect(rows(page)).toHaveCount(1);
	await expect(end(page)).toBeVisible();

	const found = [
		{ ...offlineRow(900, { title: "An old article 77" }), snippet: [] },
		{ ...offlineRow(77), snippet: [] },
	];
	await page.route(
		(url) => url.pathname === "/api/search",
		(route) => route.fulfill({ json: { items: found, next_cursor: null } }),
	);
	await comeBack();
	await page.evaluate(() => window.dispatchEvent(new Event("online")));
	await expect(row(page, 900)).toBeVisible();
	await expect(rows(page)).toHaveCount(2);
	await expect(rows(page).first()).toHaveAttribute("data-id", "77");
	await expect(end(page)).toHaveCount(0);
});
