// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import type { Source, SystemOverview } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes, expectHeadingsInOrder } from "./axe";
import { serveStatus } from "./status";

const NOW = Date.now();
const DAY = 24 * 60 * 60 * 1000;

function source(id: number, fields: Partial<Source> = {}): Source {
	return {
		id,
		kind: "rss",
		url: `https://feedora.example.com/${id}/feed`,
		title: `Source ${id}`,
		feed_title: `Source ${id}`,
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
		...fields,
	};
}

const SOURCES = [
	source(1, { title: "Ars Technica", category_id: 2, unread: 16 }),
	source(2, {
		title: "Go Blog",
		category_id: 1,
		error_since: new Date(NOW - 3 * DAY).toISOString(),
		last_error: "The feed answered 404 Not Found.",
	}),
	source(3, { title: "Daring Fireball", status: "paused" }),
	source(4, {
		title: "Le Monde",
		url: "https://www.lemonde.fr/rss/une.xml",
		in_stream: false,
		auto_summaries: true,
	}),
	source(5, { kind: "pages", title: "Saved pages" }),
];

async function serve(page: Page) {
	await serveStatus(page, {}, SOURCES);
	await page.route("/api/categories", (route) =>
		route.fulfill({
			json: [
				{ id: 1, name: "Tech" },
				{ id: 2, name: "News" },
			],
		}),
	);
	const ago = (minutes: number) =>
		new Date(NOW - minutes * 60_000).toISOString();
	const fetched: Record<number, string> = {
		1: ago(8),
		2: ago(3 * 24 * 60),
		3: ago(40 * 24 * 60),
		4: new Date(Date.now() + 60_000).toISOString(),
	};
	await page.route("/api/system", (route) =>
		route.fulfill({
			json: {
				sources: SOURCES.map(({ id }) => ({
					id,
					last_fetch_at: fetched[id] ?? null,
					articles: 10,
					// The site that refuses feed readers.
					as_browser: id === 2,
				})),
			} as Partial<SystemOverview>,
		}),
	);
}

function list(page: Page) {
	return page.getByRole("region", { name: "Sources", exact: true });
}

test("without a source, the Sources page has no search to miss", async ({
	page,
}) => {
	await serveStatus(page, {}, []);
	await page.goto("/sources");
	await expect(
		list(page).getByRole("button", { name: "Import OPML" }),
	).toBeVisible();
	await expect(list(page).getByText("No source matches.")).toBeHidden();
});

test("the Sources page groups the sources by category, with what needs a look", async ({
	page,
}) => {
	await serve(page);
	await page.goto("/sources");
	const sources = list(page);
	// The categories A-Z, then those without one, then Saved pages.
	await expect(sources.getByRole("heading", { level: 2 })).toHaveText([
		"News",
		"Tech",
		"No category",
		"Saved pages",
	]);
	const ars = sources.getByRole("link", { name: /Ars Technica/ });
	await expect(ars).toContainText("Fetched 8 min. ago · 16 unread");
	await expect(sources).toContainText(
		"Downloads your feeds and their categories",
	);
	await expect(ars).toHaveAttribute("href", "/sources/1");
	const go = sources.getByRole("link", { name: /Go Blog/ });
	await expect(go).toContainText("Fetched 3 days ago");
	await expect(go).toContainText("Can't be fetched");
	await expect(go).toContainText("Read as a browser");
	await expect(sources.getByText("Read as a browser")).toHaveCount(1);
	await expect(
		sources.getByRole("link", { name: /Daring Fireball/ }),
	).toContainText(/Fetched 40 days ago.*Paused/);
	const monde = sources.getByRole("link", { name: /Le Monde/ });
	await expect(monde).toContainText("Fetched now");
	await expect(monde).toContainText("Not in Stream");
	await expect(monde).toContainText("Auto summary");
	// Saved pages is never fetched.
	await expect(
		sources.getByRole("link", { name: /Saved pages/ }),
	).not.toContainText("Fetched");
	await expectAccessibleInBothSchemes(page, { screenshot: "sources-page" });
	await expectHeadingsInOrder(page);
});

test("the Sources page filters by name or address, and by problem or pause", async ({
	page,
}) => {
	await serve(page);
	await page.goto("/sources");
	const sources = list(page);
	const rows = sources.getByRole("listitem");
	await expect(rows).toHaveCount(5);
	await expect(sources.getByRole("radio", { name: "All 5" })).toBeChecked();
	await sources.getByRole("radio", { name: "Problems 1" }).click();
	await expect(rows).toHaveText([/Go Blog/]);
	await sources.getByRole("radio", { name: "Paused 1" }).click();
	await expect(rows).toHaveText([/Daring Fireball/]);
	await sources.getByRole("radio", { name: "All 5" }).click();
	// By its address too.
	await sources.getByRole("searchbox").fill("lemonde");
	await expect(rows).toHaveText([/Le Monde/]);
	await sources.getByRole("searchbox").fill("nothing like it");
	await expect(rows).toHaveCount(0);
	await expect(sources.getByRole("status")).toHaveText("No source matches.");
});

test("a source on the Sources page opens its details, at its own address", async ({
	page,
}) => {
	await serve(page);
	await page.goto("/sources");
	await list(page)
		.getByRole("link", { name: /Ars Technica/ })
		.click();
	await expect(page).toHaveURL("/sources/1");
	const details = page.getByRole("region", { name: "Source details" });
	await expect(details.getByRole("heading", { level: 2 })).toHaveText(
		"Ars Technica",
	);
	await expect(details.getByLabel("Name")).toBeVisible();
	await page.keyboard.press("Escape");
	await expect(page).toHaveURL("/sources");
	await expect(details.getByLabel("Name")).toHaveCount(0);
	// The focus is on its row, on a phone too, where the details hid it.
	await expect(
		list(page).getByRole("link", { name: /Ars Technica/ }),
	).toBeFocused();
});

test("Settings and the sidebar lead to the Sources page", async ({
	page,
	isMobile,
}) => {
	await serve(page);
	await page.goto("/settings#sources");
	const section = page.getByRole("region", { name: "Fetching & filters" });
	await section.getByRole("link", { name: "Manage sources" }).click();
	await expect(page).toHaveURL("/sources");
	await expect(list(page).getByRole("listitem")).toHaveCount(5);

	await page.goto("/");
	await expect(page.getByRole("heading", { name: "Stream" })).toBeVisible();
	if (isMobile) {
		await page.getByRole("button", { name: "Show sidebar" }).click();
	}
	await page.getByRole("button", { name: "Manage sources" }).click();
	await expect(page).toHaveURL("/sources");
});

test("a failing source's line shows to its end on a narrow phone", async ({
	page,
	isMobile,
}) => {
	test.skip(!isMobile, "a phone's width");
	await page.setViewportSize({ width: 320, height: 568 });
	await serve(page);
	await serveStatus(page, {}, [
		source(2, {
			title: "Go Blog",
			unread: 128,
			error_since: new Date(NOW - 3 * DAY).toISOString(),
			last_error: "The feed answered 404 Not Found.",
			in_stream: false,
			auto_summaries: true,
		}),
	]);
	await page.goto("/sources");
	const row = page.getByRole("main").getByRole("link", { name: /Go Blog/ });
	await expect(row).toContainText("Auto summary");
	const ends = await row
		.locator("span")
		.evaluateAll((spans) =>
			spans.map((span) => span.getBoundingClientRect().right),
		);
	expect(Math.max(...ends)).toBeLessThanOrEqual(320);
	expect(
		await row.evaluate((link) => link.scrollWidth - link.clientWidth),
	).toBeLessThanOrEqual(0);
});
