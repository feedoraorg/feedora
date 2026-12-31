// SPDX-License-Identifier: AGPL-3.0-only

import { readdirSync } from "node:fs";
import { expect, type Page, test } from "@playwright/test";
import type {
	Item,
	ItemRow,
	PickingChange,
	PickingUndo,
	Source,
} from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { DEFAULT_SETTINGS, isStatus, serveStatus, status } from "./status";

const SOURCE: Source = {
	id: 1,
	kind: "rss",
	url: "https://feedora.example.com/feed",
	title: "Le Monde",
	feed_title: "Le Monde",
	custom_title: null,
	text_from: "page",
	status: "active",
	unread: 2,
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

function item(id: number): Item {
	return {
		id,
		title: `Article ${id}`,
		url: `https://feedora.example.com/${id}`,
		author: null,
		published_at: "2026-11-03T09:30:00Z",
		first_seen_at: "2026-11-03T09:45:00Z",
		listed_at: "2026-11-03T09:30:00Z",
		sources: [
			{ id: 1, title: "Le Monde", comments_url: null, comments_site: null },
		],
		text: `The text of article ${id}.`,
		content_from: "page",
		text_removed: false,
		page_blocked: null,
		has_feed_text: false,
		own_text: false,
		media: null,
		lang: "en",
		expected_seconds: 2,
		read: false,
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
}

function row({ id, title, url, read, starred, picked }: Item): ItemRow {
	return {
		id,
		title,
		url,
		sources: [{ id: 1, title: "Le Monde" }],
		published_at: null,
		first_seen_at: "2026-11-03T09:45:00Z",
		listed_at: "2026-11-03T09:45:00Z",
		read,
		starred,
		picked,
		label: null,
		story_others: 0,
		picture: null,
	};
}

/** Two articles whose state the server keeps: the Stream lists both,
    Picked the picked ones, and the status counts them. */
// When the server picks an article ticked in these tests.
const TICKED_AT = "2026-11-04T10:00:00Z";

async function serve(page: Page) {
	const items: [Item, Item] = [item(1), item(2)];
	await serveStatus(page, {}, [SOURCE]);
	const picks = () => items.filter((i) => i.picked);
	await page.route(isStatus, (route) =>
		route.fulfill({
			json: status({
				unread: {
					stream: 2,
					today: 0,
					sources: [{ id: 1, count: 2 }],
					saved: [],
					topics: [],
					categories: [],
					trends: [],
				},
				picked: picks().length,
			}),
		}),
	);
	await page.route(
		(url) => url.pathname === "/api/items",
		(route) => {
			const view = new URL(route.request().url()).searchParams.get("view");
			const shown = view === "picked" ? picks() : items;
			return route.fulfill({
				json: { items: shown.map(row), next_cursor: null, newest: "n" },
			});
		},
	);
	await page.route(/\/api\/items\/\d+(\/state)?$/, (route) => {
		const request = route.request();
		const id = Number(/\/items\/(\d+)/.exec(request.url())?.[1]);
		const found = items.find((i) => i.id === id);
		if (!found) return route.fulfill({ status: 404, json: {} });
		if (request.method() === "PUT") {
			Object.assign(found, request.postDataJSON());
			const { read, starred, picked, feedback } = found;
			return route.fulfill({
				json: {
					read,
					starred,
					picked,
					picked_at: picked ? TICKED_AT : null,
					feedback,
					story_changed: [],
				},
			});
		}
		return route.fulfill({ json: found });
	});
	await page.route("/api/digests", (route) => route.fulfill({ json: [] }));
	await page.route(
		(url) => url.pathname === "/api/digests/estimate",
		(route) =>
			route.fulfill({
				json: {
					articles: picks().length,
					stories: picks().length,
					headlines: 0,
					left_out: 0,
					tokens: 1000,
					cost: 0.001,
					asks: false,
				},
			}),
	);
	// Pick articles… reads the picks as they were; its Cancel sends what it
	// changed.
	const putBack: PickingChange[][] = [];
	await page.route("/api/picks", (route) =>
		route.fulfill({
			json: {
				picks: picks().map(({ id }) => ({
					id,
					picked_at: `2026-11-03T10:0${id}:00Z`,
				})),
			},
		}),
	);
	await page.route("/api/picks/undo", (route) => {
		const { changes } = route.request().postDataJSON() as PickingUndo;
		putBack.push(changes);
		for (const { id, picked, picked_at } of changes) {
			const found = items.find((i) => i.id === id);
			if (found?.picked === picked) found.picked = picked_at !== null;
		}
		const ids = picks().map(({ id }) => id);
		return route.fulfill({
			json: { ids: ids.filter((id) => changes.some((c) => c.id === id)) },
		});
	});
	const restored: unknown[] = [];
	await page.route("/api/items/clear-picks", (route) => {
		const cleared = picks().map(({ id }) => ({
			id,
			picked_at: `2026-11-03T10:0${id}:00Z`,
		}));
		for (const found of picks()) found.picked = false;
		return route.fulfill({ json: { picks: cleared } });
	});
	// Undo: each article picked again at the time Clear picks gave.
	await page.route("/api/items/restore-picks", (route) => {
		const { picks: back } = route.request().postDataJSON();
		restored.push(...back);
		const ids = back.map(({ id }: { id: number }) => id);
		for (const found of items) if (ids.includes(found.id)) found.picked = true;
		return route.fulfill({ json: { ids } });
	});
	return Object.assign(items, { restored, putBack });
}

function sidebarPicked(page: Page) {
	return page.getByRole("navigation").getByRole("link", { name: /^Picked/ });
}

test("p and the reader's ⋯ pick an article, and Picked shows it until cleared, with Undo", async ({
	page,
	isMobile,
}) => {
	const items = await serve(page);
	await page.goto("/item/1");
	const reader = page.getByRole("region", { name: "Article", exact: true });
	await expect(
		reader.getByRole("heading", { name: "Article 1" }),
	).toBeVisible();
	if (isMobile) {
		await reader.getByRole("button", { name: "More actions" }).click();
		await page
			.getByRole("menuitem", { name: "Pick for the next digest" })
			.click();
	} else {
		await page.keyboard.press("p");
	}
	await expect(page.getByRole("alertdialog", { name: "Picked" })).toBeVisible();
	// Picked shows in the sidebar while it holds articles.
	if (isMobile) {
		await page.getByRole("button", { name: "Back to the list" }).click();
		await page.getByRole("button", { name: "Show sidebar" }).click();
	}
	await expect(sidebarPicked(page)).toContainText("1");
	await sidebarPicked(page).click();
	await expect(page).toHaveURL("/picked");
	const list = page.getByRole("region", { name: "Articles" });
	await expect(list.getByRole("link")).toHaveText([/Article 1/]);
	await expectAccessibleInBothSchemes(page, { screenshot: "picked" });

	// Clear picks empties it.
	await list.getByRole("button", { name: "List actions" }).click();
	await page.getByRole("menuitem", { name: "Clear picks" }).click();
	const cleared = page.getByRole("alertdialog", { name: "Picks cleared" });
	await expect(cleared).toBeVisible();
	await expect(list.getByRole("link")).toHaveCount(0);
	await expect(
		list.getByRole("button", { name: "Pick articles…" }),
	).toBeVisible();
	// Undo picks it again at its own time.
	await cleared.getByRole("button", { name: "Undo" }).click();
	await expect(list.getByRole("link")).toHaveText([/Article 1/]);
	expect(items.restored).toEqual([
		{ id: 1, picked_at: "2026-11-03T10:01:00Z" },
	]);
});

test("Picked belongs to Digests: first in its list, under it in the sidebar, and Write digest opens New digest on Picked", async ({
	page,
	isMobile,
}) => {
	const items = await serve(page);
	await page.goto("/digests");
	const digests = page.getByRole("region", { name: "Digests" });
	const basket = digests.getByRole("link").first();
	// Shown with no picks too, saying how to make some.
	await expect(basket).toHaveText(
		/Picked articles\s*Pick articles to write a digest of them/,
	);
	items[0].picked = true;
	await page.reload();
	await expect(basket).toHaveText(
		/Picked articles\s*1 article for your next digest/,
	);
	// In the sidebar, Picked comes right after Digests.
	if (isMobile)
		await page.getByRole("button", { name: "Show sidebar" }).click();
	const links = page.getByRole("navigation").getByRole("link");
	await expect(links.filter({ hasText: /^Picked/ })).toBeVisible();
	const names = await links.allInnerTexts();
	const digestsAt = names.findIndex((name) => name.startsWith("Digests"));
	expect(names[digestsAt + 1]).toMatch(/^Picked\s*1$/);
	if (isMobile) await page.keyboard.press("Escape");
	await expectAccessibleInBothSchemes(page, { screenshot: "picked-basket" });

	await basket.click();
	await expect(page).toHaveURL("/picked");
	await page
		.getByRole("region", { name: "Articles" })
		.getByRole("button", { name: "Write digest" })
		.click();
	await expect(page).toHaveURL("/digests");
	const form = page.getByRole("dialog", { name: "New digest" });
	await expect(form.getByRole("button", { name: /From/ })).toContainText(
		"Picked (1)",
	);
	await expect.poll(() => items[0].picked).toBe(true);
	// Once: closed, it doesn't open again on the next visit, in the app.
	await form.getByRole("button", { name: "Cancel" }).click();
	await expect(form).toHaveCount(0);
	await digests.getByRole("link", { name: /^Picked articles/ }).click();
	await expect(page).toHaveURL("/picked");
	await page.goBack();
	await expect(page).toHaveURL("/digests");
	await expect(digests.getByRole("link").first()).toBeVisible();
	await expect(form).toHaveCount(0);
	// Empty, Picked has no Write digest.
	await page.goForward();
	await page
		.getByRole("region", { name: "Articles" })
		.getByRole("button", { name: "List actions" })
		.click();
	await page.getByRole("menuitem", { name: "Clear picks" }).click();
	await expect(
		page.getByRole("region", { name: "Articles" }).getByRole("link"),
	).toHaveCount(0);
	await expect(page.getByRole("button", { name: "Write digest" })).toHaveCount(
		0,
	);
});

test("unpicking from the reader's ⋯ says so, and Undo picks it again", async ({
	page,
}) => {
	const [, second] = await serve(page);
	second.picked = true;
	await page.goto("/item/2");
	const reader = page.getByRole("region", { name: "Article", exact: true });
	await reader.getByRole("button", { name: "More actions" }).click();
	await page.getByRole("menuitem", { name: "Unpick" }).click();
	const toast = page.getByRole("alertdialog", { name: "Removed the pick" });
	await expect(toast).toBeVisible();
	await expect.poll(() => second.picked).toBe(false);
	await toast.getByRole("button", { name: "Undo" }).click();
	await expect.poll(() => second.picked).toBe(true);
});

test("Pick articles… in From ticks articles, x and j included, and Done returns with Picked", async ({
	page,
	isMobile,
}) => {
	const items = await serve(page);
	await page.goto("/digests");
	await page.getByRole("button", { name: "New digest" }).click();
	const form = page.getByRole("dialog", { name: "New digest" });
	await form.getByRole("button", { name: /From/ }).click();
	await page.getByRole("option", { name: "Pick articles…" }).click();
	await expect(page).toHaveURL("/digests/pick");
	await expect(
		page.getByRole("heading", { name: "Pick articles" }),
	).toBeVisible();
	const second = page.getByRole("checkbox", { name: "Article 2" });
	// A press anywhere on the row ticks it, and picks it at once.
	await page
		.getByText("The text of article 2")
		.or(page.getByText("Article 2", { exact: true }))
		.click();
	await expect(second).toBeChecked();
	await expect.poll(() => items[1].picked).toBe(true);
	await expect(
		page.getByRole("button", { name: "Done · 1 picked" }),
	).toBeVisible();
	if (!isMobile) {
		await page.keyboard.press("k");
		await page.keyboard.press("x");
		await expect(
			page.getByRole("checkbox", { name: "Article 1" }),
		).toBeChecked();
		await expect.poll(() => items[0].picked).toBe(true);
	}
	await expectAccessibleInBothSchemes(page, { screenshot: "picking" });
	// Twice, quickly: it goes back once.
	await page.getByRole("button", { name: /^Done/ }).dblclick();
	await expect(page).toHaveURL("/digests");
	await expect(form.getByRole("button", { name: /From/ })).toContainText(
		isMobile ? "Picked (1)" : "Picked (2)",
	);
	// Back from the picking view returns to New digest as well.
	await form.getByRole("button", { name: /From/ }).click();
	await page.getByRole("option", { name: "Pick articles…" }).click();
	await expect(page).toHaveURL("/digests/pick");
	await page.goBack();
	await expect(page).toHaveURL("/digests");
	await expect(form).toBeVisible();
});

test("Pick articles…' search box shows what search finds, ticked as any row", async ({
	page,
}) => {
	const items = await serve(page);
	const searched: string[] = [];
	await page.route(
		(url) => url.pathname === "/api/search",
		(route) => {
			const q = new URL(route.request().url()).searchParams.get("q") ?? "";
			searched.push(q);
			const found = items.filter((i) => i.title.endsWith(q));
			return route.fulfill({
				json: {
					items: found.map((i) => ({ ...row(i), snippet: [] })),
					next_cursor: null,
				},
			});
		},
	);
	await page.goto("/digests/pick");
	// The sidebar's box searches the search view; this one, the picking,
	// and its name says so.
	const box = page.getByRole("searchbox", { name: "Search articles to pick" });
	await expect(page.getByRole("checkbox")).toHaveCount(2);
	await box.fill("2");
	// Search's results take the list's place, and its choices step aside.
	await expect(page.getByRole("checkbox")).toHaveCount(1);
	await expect(page.getByRole("button", { name: /From/ })).toHaveCount(0);
	expect(searched).toEqual(["2"]);
	await page.getByText("Article 2", { exact: true }).click();
	await expect(page.getByRole("checkbox", { name: "Article 2" })).toBeChecked();
	await expect.poll(() => items[1].picked).toBe(true);
	await expectAccessibleInBothSchemes(page, { screenshot: "picking-search" });
	await box.fill("9");
	await expect(
		page.getByRole("status").filter({ hasText: "No articles match." }),
	).toBeVisible();
	// Cleared, the list is back, the tick kept.
	await page.getByRole("button", { name: "Clear search" }).click();
	await expect(page.getByRole("checkbox")).toHaveCount(2);
	await expect(page.getByRole("button", { name: /From/ })).toBeVisible();
	await expect(page.getByRole("checkbox", { name: "Article 2" })).toBeChecked();
	await expect(
		page.getByRole("button", { name: "Done · 1 picked" }),
	).toBeVisible();
});

test("Cancel, Back and Escape in Pick articles… put the picks back as they were", async ({
	page,
	isMobile,
}) => {
	const items = await serve(page);
	items[0].picked = true;
	await page.goto("/digests");
	await page.getByRole("button", { name: "New digest" }).click();
	const form = page.getByRole("dialog", { name: "New digest" });
	await form.getByRole("button", { name: /From/ }).click();
	await page.getByRole("option", { name: "Pick articles…" }).click();
	await expect(page).toHaveURL("/digests/pick");
	const first = page.getByRole("checkbox", { name: "Article 1" });
	const second = page.getByRole("checkbox", { name: "Article 2" });
	await expect(first).toBeChecked();
	await page.getByText("Article 2", { exact: true }).click();
	await page.getByText("Article 1", { exact: true }).click();
	await expect.poll(() => items.map((i) => i.picked)).toEqual([false, true]);
	await expect(second).toBeChecked();
	await page.getByRole("button", { name: "Cancel" }).click();
	await expect(page).toHaveURL("/digests");
	await expect(form).toBeVisible();
	expect(items.putBack).toEqual([
		[
			{ id: 2, picked: true, picked_at: null, left_at: TICKED_AT },
			{
				id: 1,
				picked: false,
				picked_at: "2026-11-03T10:01:00Z",
				left_at: null,
			},
		],
	]);
	expect(items.map((i) => i.picked)).toEqual([true, false]);
	await expect(form.getByRole("button", { name: /From/ })).toContainText(
		"Picked (1)",
	);
	// Back does the same, and so does Escape on a keyboard.
	for (const leave of isMobile ? ["back"] : ["back", "escape"]) {
		await form.getByRole("button", { name: /From/ }).click();
		await page.getByRole("option", { name: "Pick articles…" }).click();
		await expect(second).toBeEnabled();
		await page.getByText("Article 2", { exact: true }).click();
		await expect.poll(() => items[1].picked).toBe(true);
		if (leave === "back") await page.goBack();
		else await page.keyboard.press("Escape");
		await expect(page).toHaveURL("/digests");
		await expect(form).toBeVisible();
		await expect.poll(() => items.map((i) => i.picked)).toEqual([true, false]);
	}
});

test("Pick articles…' Cancel leaves the picks made elsewhere meanwhile", async ({
	page,
}) => {
	const items = await serve(page);
	await page.goto("/digests/pick");
	const second = page.getByRole("checkbox", { name: "Article 2" });
	await expect(second).toBeEnabled();
	// Picked on another device since the view opened.
	items[0].picked = true;
	// With nothing ticked, Cancel sends nothing.
	await page.getByRole("button", { name: "Cancel" }).click();
	await expect(page).toHaveURL("/digests");
	expect(items.putBack).toEqual([]);

	await page.goto("/digests/pick");
	await expect(second).toBeEnabled();
	items[0].picked = false;
	await page.getByText("Article 2", { exact: true }).click();
	await expect.poll(() => items[1].picked).toBe(true);
	await page.getByRole("button", { name: "Cancel" }).click();
	await expect(page).toHaveURL("/digests");
	expect(items.map((i) => i.picked)).toEqual([false, false]);
});

test("Pick articles… says when the picks can't be loaded, and tries again", async ({
	page,
}) => {
	await serve(page);
	let isUp = false;
	await page.route("/api/picks", (route) =>
		isUp || route.request().method() !== "GET"
			? route.fallback()
			: route.fulfill({
					status: 503,
					contentType: "application/problem+json",
					json: { code: "internal", detail: "Down" },
				}),
	);
	await page.goto("/digests/pick");
	const again = page.getByRole("button", { name: "Try again" });
	const box = page.getByRole("checkbox", { name: "Article 1" });
	await expect(again).toBeVisible();
	await expect(box).toBeDisabled();
	// Nothing was ticked: Cancel leaves.
	await page.getByRole("button", { name: "Cancel" }).click();
	await expect(page.getByRole("dialog", { name: "New digest" })).toBeVisible();

	await page.goto("/digests/pick");
	await expect(again).toBeVisible();
	isUp = true;
	await again.click();
	await expect(box).toBeEnabled();
	await expect(again).toHaveCount(0);
});

test("Pick articles… offers Try again when the next page can't be loaded, keeping the ticks", async ({
	page,
}) => {
	const items = await serve(page);
	let isUp = false;
	await page.route(
		(url) => url.pathname === "/api/items",
		(route) => {
			const cursor = new URL(route.request().url()).searchParams.get("cursor");
			if (cursor && !isUp)
				return route.fulfill({
					status: 404,
					contentType: "application/problem+json",
					json: { code: "not_found", detail: "Not found" },
				});
			const shown = cursor ? items[1] : items[0];
			return route.fulfill({
				json: {
					items: [row(shown)],
					next_cursor: cursor ? null : "2",
					newest: "n",
				},
			});
		},
	);
	await page.goto("/digests/pick");
	const first = page.getByRole("checkbox", { name: "Article 1" });
	await expect(first).toBeEnabled();
	await page.getByText("Article 1").click();
	await expect(first).toBeChecked();
	const again = page.getByRole("button", { name: "Try again" });
	await expect(again).toBeVisible();
	isUp = true;
	await again.click();
	await expect(page.getByRole("checkbox", { name: "Article 2" })).toBeVisible();
	await expect(first).toBeChecked();
	await expect(again).toHaveCount(0);
});

test("Picked's ⋯ opens Pick articles…, and Escape cancels into New digest", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, "Escape is a key");
	const items = await serve(page);
	items[0].picked = true;
	await page.goto("/picked");
	const list = page.getByRole("region", { name: "Articles" });
	await list.getByRole("button", { name: "List actions" }).click();
	await page.getByRole("menuitem", { name: "Pick articles…" }).click();
	await expect(page).toHaveURL("/digests/pick");
	// Starred has no choices, as its list.
	await page.getByRole("button", { name: /From/ }).click();
	await page.getByRole("option", { name: "Picked" }).click();
	await expect(page.getByRole("button", { name: /^Order/ })).toHaveCount(0);
	await expect(page.getByRole("checkbox")).toHaveCount(1);
	await page.getByRole("checkbox", { name: "Article 1" }).focus();
	await page.keyboard.press("Space");
	await expect.poll(() => items[0].picked).toBe(false);
	// Still listed: the tick can be made again.
	await expect(
		page.getByRole("checkbox", { name: "Article 1" }),
	).not.toBeChecked();
	await page.keyboard.press("x");
	await expect.poll(() => items[0].picked).toBe(true);
	await page.keyboard.press("Escape");
	await expect(page).toHaveURL("/digests");
	await expect(
		page
			.getByRole("dialog", { name: "New digest" })
			.getByRole("button", { name: /From/ }),
	).toContainText("Picked (1)");
});

test("Pick articles… fits a phone's width whatever a row's source is called", async ({
	page,
}) => {
	await serve(page);
	// A row's meta line doesn't wrap: it once widened the whole view.
	const source = "Engadget - Technology News & Expert Reviews and Much More";
	await page.route(
		(url) => url.pathname === "/api/items",
		(route) =>
			route.fulfill({
				json: {
					items: [1, 2].map((id) => ({
						...row(item(id)),
						sources: [{ id: 1, title: source }],
					})),
					next_cursor: null,
					newest: "n",
				},
			}),
	);
	await page.setViewportSize({ width: 412, height: 860 });
	await page.goto("/digests/pick");
	const tick = page.getByRole("checkbox", { name: "Article 1" });
	await expect(tick).toBeAttached();
	// The row, and the title and the meta line in it, which once ran past
	// the row's edge and were cut off.
	const rights = await page
		.getByText("Article 1", { exact: true })
		.evaluate((title) =>
			[title.closest("li"), title, title.nextElementSibling].map(
				(element) => element?.getBoundingClientRect().right,
			),
		);
	for (const right of rights) expect(right).toBeLessThanOrEqual(412);
});

test("Pick articles…' name, Cancel and Done fit a 320 px phone in every language", async ({
	page,
	isMobile,
}) => {
	test.skip(!isMobile, "a phone's header");
	test.setTimeout(90_000);
	await page.setViewportSize({ width: 320, height: 568 });
	await serve(page);
	let language = "en";
	await page.route("/api/settings", (route) =>
		route.fulfill({
			json: { ...DEFAULT_SETTINGS, interface_language: language },
		}),
	);
	for (const file of readdirSync("src/locales")) {
		if (!file.endsWith(".json")) continue;
		language = file.replace(".json", "");
		await page.goto("/digests/pick");
		await expect(page.locator("html")).toHaveAttribute("lang", language);
		await expect(page.getByRole("checkbox").first()).toBeAttached();
		for (const button of await page.locator("main header button").all()) {
			const box = await button.boundingBox();
			expect(box?.x, language).toBeGreaterThanOrEqual(0);
			expect((box?.x ?? 0) + (box?.width ?? 0), language).toBeLessThanOrEqual(
				320,
			);
		}
		const isCut = await page
			.locator("main header h1")
			.evaluate((title) => title.scrollWidth > title.clientWidth);
		expect(isCut, language).toBe(false);
	}
});

test("a pick whose answer is lost shows again once Feedora answers, sent once", async ({
	page,
}) => {
	const items = await serve(page);
	let puts = 0;
	await page.route(/\/api\/items\/1\/state$/, (route) => {
		puts++;
		// Kept by the server, its answer lost on the way.
		Object.assign(items[0], route.request().postDataJSON());
		return route.abort();
	});
	await page.goto("/digests/pick");
	const first = page.getByRole("checkbox", { name: "Article 1" });
	await expect(first).toBeEnabled();
	const read = page.waitForResponse(/\/api\/items\/1$/);
	await page.getByText("Article 1", { exact: true }).click();
	await read;
	await expect(first).toBeChecked();
	expect(puts).toBe(1);
});
