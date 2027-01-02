// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "@playwright/test";
import {
	goAway,
	keep,
	mark,
	offlineRow,
	rowLink as row,
	said,
	showSidebar,
	someRows,
} from "./library";

// Reading without Feedora (features/offline/reach.ts, answers.ts), over an API
// the tests answer, lose or leave silent.

const DAY = 24 * 60 * 60 * 1000;

test("the app opens on the kept articles, and they can be read", async ({
	page,
	isMobile,
}) => {
	await keep(page, someRows(60));
	await goAway(page);
	await page.reload();
	await expect(row(page, 60)).toBeVisible();
	await expect(page).toHaveTitle(/^\(60\)/);
	await expect(said(page)).toHaveText("Offline");
	await expect(page.getByText("Can't reach Feedora")).toHaveCount(0);

	await showSidebar(page);
	await mark(page).click();
	const about = page.getByRole("dialog", { name: "Offline" });
	await expect(about).toContainText("60 articles on this device");
	await expect(about).toContainText("Updated now");
	await page.keyboard.press("Escape");
	await expect(about).toHaveCount(0);
	// The drawer's own, once it has the focus again.
	if (isMobile)
		await expect(async () => {
			await page.keyboard.press("Escape");
			await expect(mark(page)).toHaveCount(0, { timeout: 500 });
		}).toPass();

	await row(page, 59).click();
	await expect(page.getByText("The text of article 59")).toBeVisible();
	// The next one, from the list.
	await page.keyboard.press("j");
	await expect(page.getByText("The text of article 58")).toBeVisible();
});

test("a silent Feedora leaves the kept articles in seconds", async ({
	page,
}) => {
	await keep(page, someRows(3));
	await goAway(page, { isSilent: true });
	const start = Date.now();
	await page.reload();
	await expect(row(page, 3)).toBeVisible();
	expect(Date.now() - start).toBeLessThan(6000);
	// The next ones don't wait.
	await row(page, 3).click();
	await expect(page.getByText("The text of article 3")).toBeVisible({
		timeout: 1500,
	});
});

test("losing Feedora while reading goes on, and its return too", async ({
	page,
}) => {
	await keep(page, someRows(3));
	const comeBack = await goAway(page);
	await row(page, 2).click();
	await expect(page.getByText("The text of article 2")).toBeVisible();
	await page.goBack();
	await expect(said(page)).toHaveText("Offline");

	await comeBack();
	await page.evaluate(() => window.dispatchEvent(new Event("online")));
	await expect(said(page)).toBeEmpty();
	await expect(row(page, 3)).toBeVisible();
});

test("the list says where the kept articles end, and goes on by itself", async ({
	page,
}) => {
	// As many as the server lists: there are more.
	const rows = Array.from({ length: 500 }, (_, n) => offlineRow(1000 - n));
	// Kept as starred: the list would go on after it, without those between.
	const old = offlineRow(7, {
		starred: true,
		starred_at: "2026-01-01T00:00:00Z",
		listed_at: "2020-01-01T00:00:00Z",
	});
	await keep(page, [...rows, old], 600);
	const comeBack = await goAway(page);
	await page.reload();
	const pane = page.getByRole("region", { name: "Articles" });
	const end = page.getByText("Older articles need a connection.");
	await expect(async () => {
		await pane.evaluate((pane) => pane.scrollTo(0, pane.scrollHeight));
		await expect(end).toBeVisible({ timeout: 200 });
	}).toPass();
	await expect(row(page, 501)).toBeVisible();
	await expect(row(page, 7)).toHaveCount(0);

	// From where the kept ones end.
	let cursor: string | null = null;
	await page.route(
		(url) => url.pathname === "/api/items",
		(route) => {
			cursor = new URL(route.request().url()).searchParams.get("cursor");
			return route.fulfill({
				json: {
					items: [offlineRow(500)],
					next_cursor: null,
					newest: "newest-1",
				},
			});
		},
	);
	await comeBack();
	await page.evaluate(() => window.dispatchEvent(new Event("online")));
	await expect(row(page, 500)).toBeVisible();
	expect(JSON.parse(atob(cursor ?? ""))).toEqual([rows.at(-1)?.listed_at, 501]);
});

test("what isn't kept says so", async ({ page }) => {
	await keep(page, someRows(2));
	await goAway(page);
	await page.goto("/trending/7");
	await expect(page.getByText("Not kept on this device")).toBeVisible();
	await page.goto("/search?q=linux");
	await expect(page.getByText("Not kept on this device")).toBeVisible();
	await page.goto("/item/77");
	await expect(page.getByText("Not kept on this device")).toBeVisible();
});

test("an old library still opens", async ({ page }) => {
	await keep(page, someRows(2));
	await goAway(page);
	await page.clock.setFixedTime(Date.now() + 30 * DAY);
	await page.reload();
	await showSidebar(page);
	await mark(page).click();
	await expect(page.getByText("Updated 30 days ago")).toBeVisible();
});
