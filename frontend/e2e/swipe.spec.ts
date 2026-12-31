// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import type { ItemRow, Source } from "../src/lib/apiTypes";
import { serveStatus } from "./status";
import { drag, pinch } from "./touch";

const SOURCES: Source[] = [
	{
		id: 1,
		kind: "rss",
		url: "https://feedora.example.com/feed",
		title: "Le Monde",
		feed_title: "Le Monde",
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

function row(id: number, fields: Partial<ItemRow> = {}): ItemRow {
	return {
		id,
		title: `Article ${id}`,
		url: `https://feedora.example.com/${id}`,
		sources: [{ id: 1, title: "Le Monde" }],
		published_at: null,
		first_seen_at: new Date(Date.now() - id * 60_000).toISOString(),
		listed_at: new Date(Date.now() - id * 60_000).toISOString(),
		read: false,
		starred: false,
		picked: false,
		label: null,
		story_others: 0,
		picture: null,
		...fields,
	};
}

/** Serves `rows` as the list, and records the state changes. */
async function serveRows(page: Page, rows: ItemRow[]) {
	await serveStatus(page, {}, SOURCES, {
		items: rows,
		next_cursor: null,
		newest: "newest-1",
	});
	const changes: unknown[] = [];
	const states = new Map(
		rows.map(({ id, read, starred, picked }) => [
			id,
			{ read, starred, picked, feedback: null },
		]),
	);
	await page.route(/\/api\/items\/\d+\/state$/, (route) => {
		const request = route.request();
		const id = Number(/\/items\/(\d+)/.exec(request.url())?.[1]);
		const { read_via, ...change } = request.postDataJSON();
		changes.push([id, request.postDataJSON()]);
		const state = { ...states.get(id), ...change };
		states.set(id, state);
		return route.fulfill({ json: state });
	});
	return changes;
}

function rowLink(page: Page, title: string) {
	return page
		.getByRole("region", { name: "Articles" })
		.getByRole("link", { name: new RegExp(`${title} `) });
}

test.beforeEach(({ isMobile }) => {
	test.skip(!isMobile, "swipes are for touch screens");
});

test("swiping a row right toggles read, with Undo", async ({ page }) => {
	const changes = await serveRows(page, [row(1), row(2)]);
	await page.goto("/");
	const link = rowLink(page, "Article 1");
	await expect(link).toHaveAccessibleName(/^Unread /);
	await drag(page, link, 200);
	await expect(link).not.toHaveAccessibleName(/^Unread /);
	const toast = page.getByRole("alertdialog");
	await expect(toast).toContainText("Marked as read");
	// The swipe didn't open the article.
	await expect(page).toHaveURL("/");
	await toast.getByRole("button", { name: "Undo" }).click();
	await expect(link).toHaveAccessibleName(/^Unread /);
	expect(changes).toEqual([
		[1, { read: true }],
		[1, { read: false }],
	]);

	// Again on a read row: it becomes unread.
	const read = rowLink(page, "Article 2");
	await drag(page, read, 200);
	await expect(toast).toContainText("Marked as read");
	await drag(page, read, 200);
	await expect(toast).toContainText("Marked as unread");
	await expect(read).toHaveAccessibleName(/^Unread /);
});

test("swiping a row left toggles the star; z undoes it", async ({ page }) => {
	const changes = await serveRows(page, [row(1), row(2, { starred: true })]);
	await page.goto("/");
	const link = rowLink(page, "Article 1");
	await drag(page, link, -200);
	await expect(link).toHaveAccessibleName(/ Starred$/);
	await expect(page.getByRole("alertdialog")).toContainText("Starred");
	await page.keyboard.press("z");
	await expect(link).not.toHaveAccessibleName(/ Starred$/);
	await expect(page.getByRole("alertdialog")).toBeHidden();

	const starred = rowLink(page, "Article 2");
	await drag(page, starred, -200);
	await expect(page.getByRole("alertdialog")).toContainText("Removed the star");
	await expect(starred).not.toHaveAccessibleName(/ Starred$/);
	expect(changes).toEqual([
		[1, { starred: true }],
		[1, { starred: false }],
		[2, { starred: false }],
	]);
	await expect(page).toHaveURL("/");
});

test("a row unstarred by a swipe leaves Starred; Undo brings it back", async ({
	page,
}) => {
	const changes = await serveRows(page, [
		row(1, { starred: true }),
		row(2, { starred: true }),
	]);
	await page.goto("/starred");
	const link = rowLink(page, "Article 1");
	// Every row of Starred is starred: none shows the star.
	await expect(link).not.toHaveAccessibleName(/ Starred$/);
	await drag(page, link, -200);
	const toast = page.getByRole("alertdialog");
	await expect(toast).toContainText("Removed the star");
	await expect(link).toHaveCount(0);
	await toast.getByRole("button", { name: "Undo" }).click();
	await expect(
		page.getByRole("region", { name: "Articles" }).getByRole("link"),
	).toHaveText([/^Article 1/, /^Article 2/]);
	expect(changes).toEqual([
		[1, { starred: false }],
		[1, { starred: true }],
	]);
});

test("a short swipe slides back and does nothing", async ({ page }) => {
	const changes = await serveRows(page, [row(1)]);
	await page.goto("/");
	const link = rowLink(page, "Article 1");
	await drag(page, link, 60);
	await expect(page).toHaveURL("/");
	await expect(link).toHaveAccessibleName(/^Unread /);
	await expect
		.poll(() => link.evaluate((e) => getComputedStyle(e).transform))
		.toBe("matrix(1, 0, 0, 1, 0, 0)");
	expect(changes).toEqual([]);
});

for (const first of ["left", "right"] as const) {
	test(`a pinch zooms and changes no article, the ${first} finger first`, async ({
		page,
	}) => {
		const changes = await serveRows(page, [row(1), row(2), row(3)]);
		await page.goto("/");
		await pinch(page, rowLink(page, "Article 1"), 70, 330, first);
		const scale = () => page.evaluate(() => visualViewport?.scale ?? 1);
		expect(await scale()).toBeGreaterThan(1.5);
		// Zoomed, a finger moves the page.
		const left = () => page.evaluate(() => visualViewport?.offsetLeft ?? 0);
		const before = await left();
		await drag(page, rowLink(page, "Article 2"), first === "left" ? -120 : 120);
		expect(await left()).not.toBe(before);
		// Longer than the click React Aria makes after a touch.
		await page.waitForTimeout(200);
		await expect(page).toHaveURL("/");
		expect(changes).toEqual([]);
	});
}

for (const language of ["en", "ar"]) {
	test(`the icon of a swipe shows where the row leaves (${language})`, async ({
		page,
	}) => {
		await page.addInitScript((language) => {
			Object.defineProperty(navigator, "languages", { value: [language] });
		}, language);
		await serveRows(page, [row(1)]);
		await page.goto("/");
		await expect(page.locator("html")).toHaveAttribute("lang", language);
		const link = page.getByRole("link", { name: /Article 1/ });
		const icon = link.locator("xpath=..").locator("svg:visible").first();
		const width = page.viewportSize()?.width ?? 0;
		const center = async () => {
			const box = await icon.boundingBox();
			return (box?.x ?? 0) + (box?.width ?? 0) / 2;
		};
		await drag(page, link, -150, 0, async () => {
			expect(await center()).toBeGreaterThan(width - 100);
		});
		await drag(page, link, 150, 0, async () => {
			expect(await center()).toBeLessThan(100);
		});
	});
}

test("scrolling the list swipes nothing, and a tap opens the row", async ({
	page,
}) => {
	const rows = Array.from({ length: 40 }, (_, i) => row(i + 1));
	const changes = await serveRows(page, rows);
	await page.goto("/");
	const first = rowLink(page, "Article 1");
	const top = (await first.boundingBox())?.y ?? 0;
	// Mostly up, a little sideways, as a thumb scrolls.
	await drag(page, rowLink(page, "Article 5"), 30, -250);
	await expect
		.poll(async () => (await first.boundingBox())?.y)
		.toBeLessThan(top);
	expect(changes).toEqual([]);
	await expect(page).toHaveURL("/");

	await rowLink(page, "Article 6").tap();
	await expect(page).toHaveURL("/item/6");
});

test("with reduced motion, a released row moves back at once", async ({
	page,
}) => {
	await page.emulateMedia({ reducedMotion: "reduce" });
	await serveRows(page, [row(1)]);
	await page.goto("/");
	const duration = await rowLink(page, "Article 1").evaluate(
		(e) => getComputedStyle(e).transitionDuration,
	);
	expect(duration).toBe("0s");
});
