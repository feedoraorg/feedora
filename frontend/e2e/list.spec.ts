// SPDX-License-Identifier: AGPL-3.0-only

import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, type Request, test } from "@playwright/test";
import type { ItemPage, ItemRow, Source } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { listAction } from "./listActions";
import { settled } from "./settled";
import { DEFAULT_SETTINGS, isStatus, serveStatus, status } from "./status";

// The app targets WCAG 2.2 AA.
const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

const MINUTE = 60_000;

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
		first_seen_at: new Date(Date.now() - id * 7 * MINUTE).toISOString(),
		listed_at: new Date(Date.now() - id * 7 * MINUTE).toISOString(),
		read: false,
		starred: false,
		picked: false,
		label: null,
		story_others: 0,
		picture: null,
		...fields,
	};
}

function itemPage(items: ItemRow[], fields: Partial<ItemPage> = {}): ItemPage {
	return { items, next_cursor: null, newest: "newest-1", ...fields };
}

const ROWS = [
	row(1, {
		title: "Le noyau Linux 6.18 améliore la gestion de l'énergie",
		sources: [
			{ id: 1, title: "Le Monde" },
			{ id: 2, title: "Hacker News: Best" },
		],
	}),
	row(2, {
		title: "A formal model of HTTP caching semantics",
		label: "pdf",
		// The date the list is sorted by shows: the publisher's, earlier than
		// when Feedora first saw it.
		published_at: new Date(Date.now() - 3 * 60 * MINUTE).toISOString(),
		listed_at: new Date(Date.now() - 3 * 60 * MINUTE).toISOString(),
	}),
	row(3, { title: "What is your backup strategy?", read: true, starred: true }),
	row(4, { title: "Show HN: a tiny Markdown renderer", label: "title_only" }),
];

/** Serves the list from `answer`, and records its requests. */
async function serveList(
	page: Page,
	answer: (query: URLSearchParams) => ItemPage,
) {
	const requests: URLSearchParams[] = [];
	await serveStatus(page, {}, SOURCES);
	await page.route(
		(url) => url.pathname === "/api/items",
		(route) => {
			const query = new URL(route.request().url()).searchParams;
			requests.push(query);
			const json = answer(query);
			// As on the server, Starred lists starred articles only.
			if (query.get("view") === "starred") {
				json.items = json.items.map((item) => ({ ...item, starred: true }));
			}
			return route.fulfill({ json });
		},
	);
	return requests;
}

function list(page: Page) {
	return page.getByRole("region", { name: "Articles" });
}

function filter(page: Page) {
	return page.getByRole("radiogroup", { name: "Show" });
}

test("the list shows each article's state", async ({ page }) => {
	const requests = await serveList(page, () => itemPage(ROWS));
	await page.goto("/");
	const links = list(page).getByRole("link");
	await expect(links).toHaveCount(4);
	await expect(links.nth(0)).toHaveAccessibleName(
		"Unread Le noyau Linux 6.18 améliore la gestion de l'énergie Le Monde +1 more 7 min",
	);
	await expect(links.nth(1)).toHaveAccessibleName(/ Le Monde 3 hr PDF$/);
	await expect(links.nth(2)).toHaveAccessibleName(
		/^What is your backup strategy\? .* Starred$/,
	);
	await expect(links.nth(3)).toHaveAccessibleName(/ Title only$/);
	// The boot script's request served the first page.
	expect(requests.map(String)).toEqual(["view=stream&unread=true"]);
	// Rows are whole pixels tall, so that on a standard-density screen each
	// 1 px separator falls on a pixel and none goes missing.
	const heights = await list(page)
		.getByRole("listitem")
		.evaluateAll((rows) => rows.map((r) => r.getBoundingClientRect().height));
	expect(heights.filter((height) => !Number.isInteger(height))).toEqual([]);

	await expectAccessibleInBothSchemes(page);
});

test("the keyboard's focus shows on a row, in forced colors too", async ({
	page,
}) => {
	await serveList(page, () => itemPage(ROWS));
	await page.goto("/");
	const link = list(page).getByRole("link").nth(1);
	await expect(link).toBeVisible();
	for (const forcedColors of ["none", "active"] as const) {
		await page.emulateMedia({ forcedColors });
		await list(page).getByRole("link").nth(0).focus();
		const before = await link.screenshot();
		await page.keyboard.press("Tab");
		await expect(link).toBeFocused();
		// What is painted, not the style: the row clips what is outside it.
		expect((await link.screenshot()).equals(before)).toBe(false);
		await page.keyboard.press("Shift+Tab");
		expect((await link.screenshot()).equals(before)).toBe(true);
	}
});

test("a row shows the date the list is sorted by, not a later publisher's date", async ({
	page,
}) => {
	const arrived = new Date(Date.now() - 3 * 60 * MINUTE).toISOString();
	await serveList(page, () =>
		itemPage([
			row(1, {
				published_at: new Date(Date.now() + 24 * 60 * MINUTE).toISOString(),
				first_seen_at: arrived,
				listed_at: arrived,
			}),
		]),
	);
	await page.goto("/");
	await expect(list(page).getByRole("link")).toHaveAccessibleName(/ 3 hr$/);
});

test("Compact sets each row on one line, a phone leaving out the source", async ({
	page,
	isMobile,
}) => {
	await page.addInitScript(() => localStorage.setItem("feedora.compact", "1"));
	await serveList(page, () => itemPage(ROWS));
	await page.goto("/");
	const rows = list(page).getByRole("listitem");
	await expect(rows).toHaveCount(4);
	const boxes = await rows.evaluateAll((items) =>
		items.map((item) => {
			const middle = (element: HTMLElement) => {
				const { top, bottom } = element.getBoundingClientRect();
				return (top + bottom) / 2;
			};
			const link = item.querySelector("a") as HTMLElement;
			const [title, meta] = [
				link.querySelector("[dir=auto]") as HTMLElement,
				link.lastElementChild as HTMLElement,
			];
			return {
				height: item.getBoundingClientRect().height,
				// The title and the source and time share one line, centered.
				offset: Math.abs(middle(title) - middle(meta)),
			};
		}),
	);
	for (const box of boxes) {
		// A 44 px touch target, plus the separator.
		expect(box.height).toBe(45);
		expect(box.offset).toBeLessThanOrEqual(1);
	}
	// The row still names everything, its title in full.
	const first = list(page).getByRole("link").first();
	await expect(first).toHaveAccessibleName(
		"Unread Le noyau Linux 6.18 améliore la gestion de l'énergie Le Monde +1 more 7 min",
	);
	const width = await first
		.getByText("Le Monde", { exact: true })
		.evaluate((source) => source.getBoundingClientRect().width);
	if (isMobile) expect(width).toBeLessThanOrEqual(1);
	else expect(width).toBeGreaterThan(40);

	await expectAccessibleInBothSchemes(page);
});

test("Article pictures show at the end of comfortable rows that have one", async ({
	page,
}) => {
	const picture = "/api/items/1/picture?v=20261204210000";
	await serveList(page, () =>
		itemPage([row(1, { picture }), row(2), row(3, { picture: null })]),
	);
	const asked: string[] = [];
	await page.route("/api/items/*/picture*", (route) => {
		asked.push(new URL(route.request().url()).pathname);
		return route.fulfill({ path: "public/icon-192.png" });
	});
	await page.goto("/");
	const rows = list(page).getByRole("listitem");
	await expect(rows).toHaveCount(3);
	const image = rows.nth(0).locator("img");
	await expect(image).toHaveAttribute("src", picture);
	// Nothing to read: the title names the article.
	await expect(image).toHaveAttribute("alt", "");
	await expect(list(page).getByRole("link").first()).toHaveAccessibleName(
		/^Unread Article 1 Le Monde/,
	);
	await expect(rows.nth(1).locator("img")).toHaveCount(0);
	const [title, source, box] = await Promise.all([
		rows.nth(0).getByText("Article 1").boundingBox(),
		rows.nth(0).getByText("Le Monde").boundingBox(),
		image.boundingBox(),
	]);
	// At the row's end, beside the title, in a row tall enough to hold it;
	// the source line stays right under the title.
	expect(box && title && box.x >= title.x + title.width).toBe(true);
	expect(source && title && source.y - (title.y + title.height)).toBeLessThan(
		8,
	);
	const heights = await rows.evaluateAll((items) =>
		items.map((item) => item.getBoundingClientRect().height),
	);
	expect(heights[0]).toBeGreaterThanOrEqual(89);
	expect(heights[1]).toBeLessThan(89);
	await expect.poll(() => asked).toEqual(["/api/items/1/picture"]);
	await expectAccessibleInBothSchemes(page);

	// Compact rows show none, with the setting on.
	await page.evaluate(() => localStorage.setItem("feedora.compact", "1"));
	const settingsLoaded = page.waitForResponse("**/api/settings");
	await page.reload();
	await settingsLoaded;
	await expect(rows).toHaveCount(3);
	await expect(list(page).locator("img")).toHaveCount(0);
});

test("with nothing open, the list fills the content area, a long title running to the row's end", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, "a wide window");
	await page.setViewportSize({ width: 1920, height: 1080 });
	const long = "A title long enough to wrap ".repeat(14).trim();
	await serveList(page, () => itemPage([row(1, { title: long }), ...ROWS]));
	await page.goto("/");
	const main = await page.getByRole("main").boundingBox();
	const header = await list(page).locator("header").boundingBox();
	const first = await list(page).getByRole("link").first().boundingBox();
	if (!main || !header || !first) throw new Error("not laid out");
	// The bar and the rows reach the window's edge, as a page's bar does.
	expect(header.x + header.width).toBe(main.x + main.width);
	expect(first.x + first.width).toBe(main.x + main.width);
	// A title that wraps does so at the row's end, not at a reading length.
	const title = await list(page).getByText(long).boundingBox();
	if (!title) throw new Error("not laid out");
	expect(title.width).toBeGreaterThan(first.width * 0.8);
});

test("without Article pictures, no row shows one", async ({ page }) => {
	await serveList(page, () =>
		itemPage([row(1, { picture: "/api/items/1/picture?v=1" })]),
	);
	await page.route("/api/settings", (route) =>
		route.fulfill({ json: { ...DEFAULT_SETTINGS, article_pictures: false } }),
	);
	const settingsLoaded = page.waitForResponse("**/api/settings");
	await page.goto("/");
	await settingsLoaded;
	await expect(list(page).getByRole("listitem")).toHaveCount(1);
	await expect(list(page).locator("img")).toHaveCount(0);
});

test("opening an article marks its row as current", async ({
	page,
	isMobile,
}) => {
	await serveList(page, () => itemPage(ROWS));
	await page.goto("/");
	await list(page)
		.getByRole("link", { name: /HTTP caching/ })
		.click();
	await expect(page).toHaveURL("/item/2");
	// The phone shows the reader instead of the list.
	const row = page.getByRole("link", {
		name: /HTTP caching/,
		includeHidden: isMobile,
	});
	await expect(row).toHaveAttribute("aria-current", "page");
	if (isMobile) await expect(list(page)).toBeHidden();
	else await expect(row).toBeVisible();
});

test("Back retraces the views opened from the sidebar, the article in them too", async ({
	page,
	isMobile,
}) => {
	// A phone's reader covers the sidebar.
	test.skip(isMobile);
	await serveList(page, () => itemPage(ROWS));
	await page.goto("/");
	const sidebar = page.getByRole("navigation", { name: "Sources and views" });
	await sidebar.getByRole("link", { name: /Starred/ }).click();
	await expect(page).toHaveURL("/starred");
	await list(page)
		.getByRole("link", { name: /HTTP caching/ })
		.click();
	await expect(page).toHaveURL("/starred/item/2");
	await sidebar.getByRole("link", { name: /Le Monde/ }).click();
	await expect(page).toHaveURL("/source/1");

	await page.goBack();
	await expect(page).toHaveURL("/starred/item/2");
	await page.goBack();
	await expect(page).toHaveURL("/starred");
	await page.goBack();
	await expect(page).toHaveURL("/");
	await expect(page.getByRole("heading", { name: "Stream" })).toBeVisible();

	// Stream from a view goes back to Stream's own entry.
	await sidebar.getByRole("link", { name: /Starred/ }).click();
	await sidebar.getByRole("link", { name: /Stream/ }).click();
	await expect(page).toHaveURL("/");
	await page.goBack();
	await expect(page).toHaveURL("about:blank");
});

test("a view opened again moves to the top of Back's way, never twice", async ({
	page,
	isMobile,
}) => {
	await serveList(page, () => itemPage(ROWS));
	await serveStatus(page, {}, [
		...SOURCES,
		{
			...(SOURCES[0] as Source),
			id: 2,
			title: "Hacker News",
			feed_title: "Hacker News",
		},
	]);
	await page.goto("/");
	await expect(page.getByRole("heading", { name: "Stream" })).toBeVisible();
	const sidebar = page.getByRole("navigation", { name: "Sources and views" });
	const pick = async (name: RegExp, url: string) => {
		if (isMobile)
			await page.getByRole("button", { name: "Show sidebar" }).click();
		await sidebar.getByRole("link", { name }).click();
		await expect(page).toHaveURL(url);
	};
	const back = async (url: string) => {
		await page.goBack();
		await expect(page).toHaveURL(url);
	};
	await pick(/Le Monde/, "/source/1");
	await pick(/Hacker News/, "/source/2");
	await pick(/Starred/, "/starred");
	await back("/source/2");
	await back("/source/1");
	await back("/");

	// Le Monde, Starred, Le Monde again: Starred, then Stream.
	await pick(/Le Monde/, "/source/1");
	await pick(/Starred/, "/starred");
	await pick(/Le Monde/, "/source/1");
	await back("/starred");
	await back("/");
	await expect(page.getByRole("heading", { name: "Stream" })).toBeVisible();
	await back("about:blank");
});

test("Unread | All is remembered per view on this device", async ({ page }) => {
	const requests = await serveList(page, () => itemPage(ROWS));
	const last = () => String(requests.at(-1));
	await page.goto("/source/1");
	await expect(
		filter(page).getByRole("radio", { name: "Unread" }),
	).toBeChecked();
	expect(last()).toBe("view=source&id=1&unread=true");

	await filter(page).getByRole("radio", { name: "All" }).click();
	await expect.poll(last).toBe("view=source&id=1");
	await page.reload();
	await expect(filter(page).getByRole("radio", { name: "All" })).toBeChecked();
	expect(last()).toBe("view=source&id=1");

	// Other views keep their own choice; Starred has none.
	await page.goto("/");
	await expect(
		filter(page).getByRole("radio", { name: "Unread" }),
	).toBeChecked();
	await page.goto("/starred");
	await expect(list(page).getByRole("link")).toHaveCount(4);
	expect(last()).toBe("view=starred");
	await expect(filter(page)).toHaveCount(0);
});

for (const [what, methods] of [
	["blocks storage", ["getItem", "setItem", "removeItem"]],
	["has no room left in storage", ["setItem"]],
] as const) {
	test(`choices still apply where the browser ${what}`, async ({
		page,
		isMobile,
	}) => {
		const requests = await serveList(page, () => itemPage(ROWS));
		const last = () => String(requests.at(-1));
		await page.addInitScript((names) => {
			for (const name of names)
				Storage.prototype[name] = () => {
					throw new DOMException("refused", "QuotaExceededError");
				};
		}, methods);
		await page.goto("/");
		await expect.poll(last).toBe("view=stream&unread=true");
		await filter(page).getByRole("radio", { name: "All" }).click();
		await expect.poll(last).toBe("view=stream");
		await filter(page).getByRole("radio", { name: "Unread" }).click();
		await expect(
			filter(page).getByRole("radio", { name: "Unread" }),
		).toBeChecked();
		if (isMobile) return;
		const sidebar = page.getByRole("navigation", { name: "Sources and views" });
		await page.keyboard.press("b");
		await expect(sidebar).toBeHidden();
		await page.keyboard.press("b");
		await expect(sidebar).toBeVisible();
	});
}

test("Most relevant says when its order changed while the list loaded", async ({
	page,
}) => {
	const pages = (first: number) =>
		Array.from({ length: 50 }, (_, n) => row(first + n));
	let learned = true;
	const requests = await serveList(page, (query) =>
		query.has("cursor")
			? itemPage(pages(51), { reranked: learned })
			: itemPage(pages(1), { next_cursor: "50" }),
	);
	const cursors = () => requests.filter((query) => query.has("cursor")).length;
	const toEnd = async (loads: number) => {
		await expect(
			list(page).getByText("Article 1", { exact: true }),
		).toBeVisible();
		await list(page).evaluate((pane) => pane.scrollTo(0, pane.scrollHeight));
		await expect.poll(cursors).toBe(loads);
		await list(page).evaluate((pane) => pane.scrollTo(0, pane.scrollHeight));
		await expect(
			list(page).getByText("Article 100", { exact: true }),
		).toBeInViewport();
	};
	const note = page.getByText(/some articles may have moved up/);
	await page.goto("/");
	await toEnd(1);
	await expect(note).toBeInViewport();
	await expectAccessibleInBothSchemes(page);

	learned = false;
	await list(page)
		.getByRole("button", { name: "Refresh", exact: true })
		.click();
	await toEnd(2);
	await expect(note).toHaveCount(0);
});

test("the Order menu is remembered per view and said above the rows, Starred has none", async ({
	page,
}) => {
	const requests = await serveList(page, () => itemPage(ROWS));
	const last = () => String(requests.at(-1));
	const button = page.getByRole("button", { name: /^Order: / });
	const choose = async (name: string) => {
		await button.click();
		await page.getByRole("menuitemradio", { name }).click();
	};
	await page.goto("/");
	// Newest by default, which goes without saying.
	const line = page.getByText(/^(Most relevant|Oldest) first$/);
	await expect(button).toHaveAccessibleName("Order: Newest");
	expect(last()).toBe("view=stream&unread=true");
	await expect(line).toHaveCount(0);
	await button.click();
	await expect(
		page.getByRole("menuitemradio", { name: "Newest" }),
	).toBeChecked();
	await expectAccessibleInBothSchemes(page);
	await page.keyboard.press("Escape");

	await choose("Most relevant");
	await expect.poll(last).toBe("view=stream&unread=true&order=top");
	await page.reload();
	await expect(button).toHaveAccessibleName("Order: Most relevant");
	expect(last()).toBe("view=stream&unread=true&order=top");
	await expect(line).toHaveText("Most relevant first");
	await choose("Newest");
	await expect.poll(last).toBe("view=stream&unread=true");
	await choose("Oldest");
	await expect.poll(last).toBe("view=stream&unread=true&order=oldest");
	await expect(button).toHaveAccessibleName("Order: Oldest");
	await expect(line).toHaveText("Oldest first");
	// The boot script's request asks for the same order.
	await page.reload();
	await expect(button).toHaveAccessibleName("Order: Oldest");
	expect(requests.map(String).slice(-1)).toEqual([
		"view=stream&unread=true&order=oldest",
	]);

	await choose("Most relevant");
	await expect.poll(last).toBe("view=stream&unread=true&order=top");

	await page.goto("/source/1");
	await expect(button).toHaveAccessibleName("Order: Newest");
	await expect(line).toHaveCount(0);
	// The view's name stays in the header beside its controls.
	await expect(page.getByRole("heading", { name: "Le Monde" })).toBeVisible();
	await page.goto("/starred");
	await expect(list(page).getByRole("link")).toHaveCount(4);
	expect(last()).toBe("view=starred");
	await expect(button).toHaveCount(0);
});

test("an empty Unread list is all caught up, with a way to All", async ({
	page,
}) => {
	await serveList(page, (query) => itemPage(query.has("unread") ? [] : ROWS));
	await page.goto("/");
	await expect(list(page)).toContainText("All caught up");
	await list(page).getByRole("button", { name: "Show all articles" }).click();
	await expect(filter(page).getByRole("radio", { name: "All" })).toBeChecked();
	await expect(list(page).getByRole("link")).toHaveCount(4);
});

test("the next 50 articles load near the end of the list", async ({ page }) => {
	const first = Array.from({ length: 50 }, (_, i) => row(i + 1));
	await serveList(page, (query) =>
		query.get("cursor") === "page-2"
			? itemPage([row(51), row(52)])
			: itemPage(first, { next_cursor: "page-2" }),
	);
	await page.goto("/");
	await expect(list(page).getByRole("link")).toHaveCount(50);
	await list(page)
		.getByRole("link", { name: /Article 50\b/ })
		.scrollIntoViewIfNeeded();
	await expect(list(page).getByRole("link")).toHaveCount(52);
});

test("more articles don't ask for the sources again", async ({ page }) => {
	let asked = 0;
	page.on("request", (request) => {
		if (new URL(request.url()).pathname === "/api/sources") asked++;
	});
	const first = Array.from({ length: 50 }, (_, i) => row(i + 1));
	await serveList(page, (query) =>
		query.get("cursor") === "page-2"
			? itemPage([row(51), row(52)])
			: itemPage(first, { next_cursor: "page-2" }),
	);
	await page.goto("/");
	await expect(list(page).getByRole("link")).toHaveCount(50);
	await expect.poll(() => asked).toBeGreaterThan(0);
	// Each answer is in: a request under way would serve the new rows too.
	await page.waitForLoadState("networkidle");
	const before = asked;

	await list(page)
		.getByRole("link", { name: /Article 50\b/ })
		.scrollIntoViewIfNeeded();
	await expect(list(page).getByRole("link")).toHaveCount(52);
	await page.waitForLoadState("networkidle");

	expect(asked).toBe(before);
});

test("an article that moves down while the list loads shows once", async ({
	page,
}) => {
	const first = Array.from({ length: 50 }, (_, i) => row(i + 1));
	await serveList(page, (query) =>
		query.get("cursor") === "page-2"
			? itemPage([row(51), row(3), row(52)])
			: itemPage(first, { next_cursor: "page-2" }),
	);
	await page.goto("/");
	await list(page)
		.getByRole("link", { name: /Article 50\b/ })
		.scrollIntoViewIfNeeded();
	await expect(
		list(page).getByRole("link", { name: /Article 52\b/ }),
	).toBeVisible();
	await expect(list(page).getByRole("link")).toHaveCount(52);
});

test('"N new" overlays the list until Refresh loads them', async ({ page }) => {
	await page.clock.install();
	let newest = "newest-1";
	let rows = ROWS;
	await serveList(page, () => itemPage(rows, { newest }));
	const since: (string | null)[] = [];
	await page.route(isStatus, (route) => {
		const query = new URL(route.request().url()).searchParams;
		since.push(query.get("since"));
		const arrived = query.get("since") === newest ? 0 : 2;
		return route.fulfill({
			json: status({
				newest,
				new: query.has("since")
					? {
							stream: arrived,
							today: 0,
							sources: [{ id: 1, count: arrived }],
							saved: [],
							topics: [],
							categories: [],
							trends: [],
						}
					: null,
			}),
		});
	});
	await page.goto("/");
	await expect(list(page).getByRole("link")).toHaveCount(4);
	const banner = page.getByRole("status", { name: "New articles" });
	await expect(banner).toBeEmpty();

	// Two articles arrive; the next poll counts them, the rows stay.
	newest = "newest-2";
	rows = [row(10, { title: "Fresh" }), row(11, { title: "Fresher" }), ...ROWS];
	const top = await list(page).getByRole("link").first().boundingBox();
	await page.clock.runFor(60_000);
	await expect(banner).toHaveText("2 newRefresh");
	expect(since).toEqual([null, "newest-1"]);
	expect(await list(page).getByRole("link").first().boundingBox()).toEqual(top);

	const loaded = page.waitForRequest((request: Request) =>
		request.url().includes("/api/items"),
	);
	await banner.getByRole("button", { name: "Refresh" }).click();
	await loaded;
	await expect(list(page).getByRole("link")).toHaveCount(6);
	await expect(banner).toBeEmpty();
	await page.clock.runFor(60_000);
	await expect.poll(() => since.at(-1)).toBe("newest-2");
	await expect(banner).toBeEmpty();
});

test("an empty list shows new articles at once, without a banner", async ({
	page,
}) => {
	await page.clock.install();
	let newest = "newest-1";
	let rows: ItemRow[] = [];
	await serveList(page, () => itemPage(rows, { newest }));
	await page.route(isStatus, (route) => {
		const query = new URL(route.request().url()).searchParams;
		const arrived = query.get("since") === newest ? 0 : 2;
		return route.fulfill({
			json: status({
				newest,
				new: query.has("since")
					? {
							stream: arrived,
							today: 0,
							sources: [{ id: 1, count: arrived }],
							saved: [],
							topics: [],
							categories: [],
							trends: [],
						}
					: null,
			}),
		});
	});
	await page.goto("/");
	await expect(list(page)).toContainText("All caught up");

	newest = "newest-2";
	rows = [row(10, { title: "Fresh" }), row(11, { title: "Fresher" })];
	await page.clock.runFor(60_000);
	await expect(list(page).getByRole("link")).toHaveCount(2);
	await expect(page.getByRole("status", { name: "New articles" })).toBeEmpty();
});

test("Mark all as read confirms the count, and Undo restores the rows", async ({
	page,
}) => {
	await serveList(page, () => itemPage(ROWS));
	await page.route(isStatus, (route) =>
		route.fulfill({
			json: status({
				unread: {
					stream: 3,
					today: 0,
					sources: [],
					saved: [],
					topics: [],
					categories: [],
					trends: [],
				},
			}),
		}),
	);
	const posts: unknown[] = [];
	await page.route(/\/api\/items\/mark-(un)?read$/, (route) => {
		const body = route.request().postDataJSON();
		posts.push([new URL(route.request().url()).pathname, body]);
		return route.fulfill({
			json: { ids: body.ids ?? [1, 2, 4], read_at: "2026-11-03T10:00:00Z" },
		});
	});
	await page.goto("/");
	const unreadRows = list(page).getByRole("link", { name: /^Unread / });
	await expect(unreadRows).toHaveCount(3);
	await listAction(page, "Mark all as read");
	const dialog = page.getByRole("alertdialog", { name: "Mark all as read?" });
	await expect(dialog).toHaveAccessibleDescription(
		"3 unread articles in Stream will be marked as read.",
	);
	await settled(page);
	const results = await new AxeBuilder({ page }).withTags(WCAG_TAGS).analyze();
	expect(results.violations).toEqual([]);
	await dialog.getByRole("button", { name: "Mark as read" }).click();
	await expect(unreadRows).toHaveCount(0);
	expect(posts).toEqual([
		// The list's newest-article marker when it loaded.
		["/api/items/mark-read", { view: "stream", up_to: "newest-1" }],
	]);

	const toast = page.getByRole("alertdialog").filter({
		hasText: "Marked 3 articles as read",
	});
	await toast.getByRole("button", { name: "Undo" }).click();
	await expect(unreadRows).toHaveCount(3);
	expect(posts.at(-1)).toEqual([
		"/api/items/mark-unread",
		{ ids: [1, 2, 4], read_at: "2026-11-03T10:00:00Z" },
	]);
	// The dialog gave the focus back to the ⋯ menu's button.
	await expect(
		list(page).getByRole("button", { name: "List actions" }),
	).toBeFocused();
});

test("the ⋯ menu undoes the last Mark all as read once its toast is gone", async ({
	page,
	isMobile,
}) => {
	await page.clock.install();
	const unread = new Set([1, 2]);
	await serveList(page, () =>
		itemPage([1, 2, 3].map((id) => row(id, { read: !unread.has(id) }))),
	);
	await page.route(isStatus, (route) =>
		route.fulfill({
			json: status({
				unread: {
					stream: unread.size,
					today: unread.size,
					sources: [],
					saved: [],
					topics: [],
					categories: [],
					trends: [],
				},
			}),
		}),
	);
	let undone: unknown;
	await page.route(/\/api\/items\/mark-(un)?read$/, (route) => {
		const isUndo = route.request().url().endsWith("mark-unread");
		if (isUndo) undone = route.request().postDataJSON();
		for (const id of [1, 2]) isUndo ? unread.add(id) : unread.delete(id);
		return route.fulfill({
			json: { ids: [1, 2], read_at: "2026-11-03T10:00:00Z" },
		});
	});
	await page.goto("/");
	const unreadRows = list(page).getByRole("link", { name: /^Unread / });
	await expect(unreadRows).toHaveCount(2);
	await listAction(page, "Mark all as read");
	await page
		.getByRole("alertdialog", { name: "Mark all as read?" })
		.getByRole("button", { name: "Mark as read" })
		.click();
	await expect(unreadRows).toHaveCount(0);
	const undo = page.getByRole("button", { name: "Undo" });
	await expect(undo).toBeVisible();
	await page.clock.runFor(30_000);
	await expect(undo).toBeHidden();

	// Only in the list it was made in.
	const menu = list(page).getByRole("button", { name: "List actions" });
	if (!isMobile) {
		await page.getByRole("link", { name: /^Today/ }).click();
		const title = page.getByRole("heading", { level: 1 });
		await expect(title).toHaveText("Today");
		await menu.click();
		await expect(page.getByRole("menuitem")).toHaveText(["Mark all as read"]);
		await page.keyboard.press("Escape");
		await expect(page.getByRole("menu")).toBeHidden();
		await page.getByRole("link", { name: /^Stream/ }).click();
		await expect(title).toHaveText("Stream");
	}
	await listAction(page, "Undo mark as read");
	await expect(unreadRows).toHaveCount(2);
	expect(undone).toEqual({ ids: [1, 2], read_at: "2026-11-03T10:00:00Z" });
	await expect(menu).toBeFocused();
	await menu.click();
	await expect(page.getByRole("menuitem")).toHaveText(["Mark all as read"]);
});

test("an Undo of Mark all as read whose answer is lost offers Refresh", async ({
	page,
}) => {
	const unread = new Set([1, 2]);
	await serveList(page, () =>
		itemPage([1, 2].map((id) => row(id, { read: !unread.has(id) }))),
	);
	await page.route(isStatus, (route) =>
		route.fulfill({
			json: status({ unread: { ...status().unread, stream: unread.size } }),
		}),
	);
	await page.route(/\/api\/items\/mark-read$/, (route) => {
		unread.clear();
		return route.fulfill({
			json: { ids: [1, 2], read_at: "2026-11-03T10:00:00Z" },
		});
	});
	// Undone, but the page isn't told.
	await page.route(/\/api\/items\/mark-unread$/, (route) => {
		unread.add(1).add(2);
		return route.abort();
	});
	await page.goto("/");
	const unreadRows = list(page).getByRole("link", { name: /^Unread / });
	await expect(unreadRows).toHaveCount(2);
	await listAction(page, "Mark all as read");
	await page.getByRole("button", { name: "Mark as read" }).click();
	await expect(unreadRows).toHaveCount(0);
	await page.getByRole("button", { name: "Undo" }).click();
	const toast = page.getByRole("alertdialog");
	await expect(toast).toContainText("The connection was lost");
	await toast.getByRole("button", { name: "Refresh" }).click();
	await expect(unreadRows).toHaveCount(2);
});

test("Mark all as read refuses an edited search, and says when its answer is lost", async ({
	page,
}) => {
	const loads = await serveList(page, () => ({
		...itemPage(ROWS),
		definition: `words-${loads.length}`,
	}));
	await page.route("/api/saved-searches", (route) =>
		route.fulfill({
			json: [{ id: 7, name: "Energy", query: "solar", source_id: null }],
		}),
	);
	await page.route(isStatus, (route) =>
		route.fulfill({
			json: status({
				unread: {
					stream: 3,
					today: 0,
					sources: [],
					saved: [{ id: 7, count: 3 }],
					topics: [],
					categories: [],
					trends: [],
				},
			}),
		}),
	);
	const posts: unknown[] = [];
	await page.route(/\/api\/items\/mark-read$/, (route) => {
		posts.push(route.request().postDataJSON().definition);
		if (posts.length === 2) return route.abort();
		return route.fulfill({
			status: 409,
			contentType: "application/problem+json",
			json: { code: "view_changed", detail: "Edited." },
		});
	});
	await page.goto("/saved/7");
	const unreadRows = list(page).getByRole("link", { name: /^Unread / });
	await expect(unreadRows).toHaveCount(3);
	const toast = page.getByRole("alertdialog");
	for (const said of [/^This list was edited/, /may be marked as read/]) {
		const before = loads.length;
		await listAction(page, "Mark all as read");
		await page.getByRole("button", { name: "Mark as read" }).click();
		await expect(toast).toContainText(said);
		// Nothing is shown as read before Feedora says so.
		await expect(unreadRows).toHaveCount(3);
		await toast.getByRole("button", { name: "Refresh" }).click();
		await expect.poll(() => loads.length).toBe(before + 1);
	}
	expect(posts).toEqual(["words-1", "words-2"]);
});

test("Today, after Stream in the sidebar, lists today's articles and marks only them read", async ({
	page,
	isMobile,
}) => {
	const requests = await serveList(page, (query) =>
		itemPage(query.get("view") === "today" ? ROWS.slice(0, 2) : ROWS),
	);
	await page.route(isStatus, (route) =>
		route.fulfill({
			json: status({
				unread: {
					stream: 4,
					today: 2,
					sources: [],
					saved: [],
					topics: [],
					categories: [],
					trends: [],
				},
			}),
		}),
	);
	const posts: unknown[] = [];
	await page.route(/\/api\/items\/mark-read$/, (route) => {
		posts.push(route.request().postDataJSON());
		return route.fulfill({ json: { ids: [1, 2] } });
	});
	await page.goto("/");
	if (isMobile)
		await page.getByRole("button", { name: "Show sidebar" }).click();
	const sidebar = page.getByRole("navigation");
	await expect(sidebar.getByRole("link").nth(1)).toHaveText(/^Today\s*2$/);
	await sidebar.getByRole("link", { name: /^Today/ }).click();
	await expect(page).toHaveURL("/today");
	await expect(page).toHaveTitle("(2) Today · Feedora");
	await expect(
		list(page).getByRole("heading", { name: "Today" }),
	).toBeVisible();
	await expect(list(page).getByRole("link")).toHaveCount(2);
	expect(requests.at(-1)?.get("view")).toBe("today");
	await expectAccessibleInBothSchemes(page, { screenshot: "today" });

	await listAction(page, "Mark all as read");
	const dialog = page.getByRole("alertdialog", { name: "Mark all as read?" });
	await expect(dialog).toContainText(
		"2 unread articles in Today will be marked as read.",
	);
	await dialog.getByRole("button", { name: "Mark as read" }).click();
	await expect
		.poll(() => posts)
		.toEqual([{ view: "today", up_to: "newest-1" }]);
});

test("Cancel marks nothing, and Starred has no Mark all as read", async ({
	page,
}) => {
	await serveList(page, () => itemPage(ROWS));
	await page.route(isStatus, (route) =>
		route.fulfill({
			json: status({
				unread: {
					stream: 3,
					today: 0,
					sources: [],
					saved: [],
					topics: [],
					categories: [],
					trends: [],
				},
			}),
		}),
	);
	let posted = false;
	await page.route(/\/api\/items\/mark-read$/, (route) => {
		posted = true;
		return route.abort();
	});
	await page.goto("/");
	await listAction(page, "Mark all as read");
	await page.getByRole("button", { name: "Cancel" }).click();
	await expect(page.getByRole("alertdialog")).toBeHidden();
	expect(posted).toBe(false);
	// With nothing unread, it says so instead of asking.
	await page.route(isStatus, (route) => route.fulfill({ json: status() }));
	await page.reload();
	await listAction(page, "Mark all as read");
	await expect(page.getByRole("alertdialog")).toContainText(
		"No unread articles to mark as read.",
	);
	expect(posted).toBe(false);
	await page.goto("/starred");
	await expect(list(page).getByRole("link")).toHaveCount(4);
	await expect(
		page.getByRole("button", { name: "Mark all as read" }),
	).toHaveCount(0);
	// Starred's ⋯ holds Feed address… alone.
	await list(page).getByRole("button", { name: "List actions" }).click();
	await expect(page.getByRole("menuitem")).toHaveText(["Feed address…"]);
});

test("the list header is the same at every width, its actions in ⋯", async ({
	page,
	isMobile,
}) => {
	await serveList(page, () => itemPage(ROWS));
	await page.goto("/");
	const header = list(page).locator("header");
	const check = async () => {
		await expect(header.getByRole("radiogroup")).toBeVisible();
		await expect(
			header.getByRole("button", { name: "Order: Newest" }),
		).toBeVisible();
		await expect(
			header.getByRole("button", { name: "Mark all as read" }),
		).toHaveCount(0);
		await header.getByRole("button", { name: "List actions" }).click();
		await expect(page.getByRole("menuitem")).toHaveText(["Mark all as read"]);
		await page.keyboard.press("Escape");
	};
	await check();
	if (isMobile) return;
	// A header wide enough for more has the same controls.
	await page.setViewportSize({ width: 1920, height: 1080 });
	expect((await header.boundingBox())?.width).toBeGreaterThan(480);
	await check();
});

/** Scrolls the list pane to `top` of its heights down, and waits for its
    scroll event. */
async function scrollList(page: Page, top: number) {
	await list(page).evaluate(
		(pane, heights) =>
			new Promise<void>((done) => {
				pane.addEventListener("scroll", () => done(), { once: true });
				pane.scrollTo(0, Math.round(heights * pane.clientHeight));
			}),
		top,
	);
}

test("Back to the top shows on scrolling up, and moves to the title", async ({
	page,
}) => {
	const rows = Array.from({ length: 150 }, (_, index) => row(index + 1));
	await serveList(page, () => itemPage(rows));
	await page.goto("/");
	await expect(list(page).getByRole("listitem")).toHaveCount(150);
	const toTop = list(page).getByRole("button", { name: "Back to the top" });

	// Reading on, however far, it stays out of the way.
	await scrollList(page, 3);
	await expect(toTop).toBeHidden();
	// Scrolling back up shows it, past the first height.
	await scrollList(page, 1.6);
	await expect(toTop).toBeVisible();
	await expectAccessibleInBothSchemes(page);
	// Scrolling down again hides it.
	await scrollList(page, 3);
	await expect(toTop).toBeHidden();

	await scrollList(page, 2.8);
	await toTop.click();
	await expect
		.poll(() => list(page).evaluate((pane) => pane.scrollTop))
		.toBe(0);
	await expect(list(page).getByRole("heading", { level: 1 })).toBeFocused();
	await expect(toTop).toBeHidden();
	// The rows already loaded stay.
	await expect(list(page).getByRole("listitem")).toHaveCount(150);
});

test("pressing the list's title scrolls it back to the top", async ({
	page,
}) => {
	const rows = Array.from({ length: 60 }, (_, index) => row(index + 1));
	await serveList(page, () => itemPage(rows));
	await page.goto("/");
	await expect(list(page).getByRole("listitem")).toHaveCount(60);
	const title = list(page).getByRole("heading", { level: 1 });
	// The heading keeps its name, and the title adds no Tab stop.
	await expect(title).toHaveAccessibleName("Stream");
	await expect(title.getByRole("button")).toHaveAttribute("tabindex", "-1");
	await scrollList(page, 1);
	await title.click();
	await expect
		.poll(() => list(page).evaluate((pane) => pane.scrollTop))
		.toBe(0);
});
