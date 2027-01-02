// SPDX-License-Identifier: AGPL-3.0-only

import AxeBuilder from "@axe-core/playwright";
import { expect, type Locator, type Page, test } from "@playwright/test";
import type { Item, ItemRow, Source } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes, WCAG_TAGS } from "./axe";
import { goOffline, goOnline } from "./offline";
import { settled } from "./settled";
import { DEFAULT_SETTINGS, isStatus, serveStatus, status } from "./status";
import { doubleTap, drag, pinch } from "./touch";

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
	{
		id: 2,
		kind: "hn",
		url: "https://news.ycombinator.com/best",
		title: "Hacker News: Best",
		feed_title: "Hacker News: Best",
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

const TEXT = `Le noyau consomme moins d'énergie en veille.

## Ce qui change

- Un *nouveau* pilote
- [La note de version](https://feedora.example.com/notes) et [un piège](javascript:alert(1))

![Un graphique](https://feedora.example.com/chart.png#feedora-size=640x360)

\`\`\`sh
uname -r
\`\`\`

[▶ Video · youtube.com](https://www.youtube.com/watch?v=abc)

<script>alert("x")</script>
`;

function item(id: number, fields: Partial<Item> = {}): Item {
	return {
		id,
		title: "Le noyau Linux 6.18 améliore la gestion de l'énergie",
		url: `https://feedora.example.com/${id}`,
		author: null,
		published_at: "2026-11-03T09:30:00Z",
		first_seen_at: "2026-11-03T09:45:00Z",
		listed_at: "2026-11-03T09:30:00Z",
		sources: [
			{ id: 1, title: "Le Monde", comments_url: null, comments_site: null },
			{
				id: 2,
				title: "Hacker News: Best",
				comments_url: "https://news.ycombinator.com/item?id=1",
				comments_site: "Hacker News",
			},
		],
		text: TEXT,
		content_from: "page",
		text_removed: false,
		page_blocked: null,
		has_feed_text: false,
		own_text: false,
		media: null,
		lang: "fr",
		expected_seconds: 100,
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
		...fields,
	};
}

function row({ id, title, url, read, starred, sources }: Item): ItemRow {
	return {
		id,
		title,
		url,
		sources: [{ id: 1, title: "Le Monde", sender: sources[0]?.sender }],
		published_at: null,
		first_seen_at: new Date().toISOString(),
		listed_at: new Date().toISOString(),
		read,
		starred,
		picked: false,
		label: null,
		story_others: 0,
		picture: null,
	};
}

/** Serves the list and the articles of `items`, and records state changes.
    A change to an article listed in `failing` answers 500. */
async function serveItems(page: Page, items: Item[], failing: number[] = []) {
	await serveStatus(
		page,
		{ time_zone: "Europe/Paris", topic_suggestions: 0 },
		SOURCES,
		{
			items: items.map(row),
			next_cursor: null,
			newest: "newest-1",
		},
	);
	// The articles' images: one that exists, any other is missing.
	await page.route("https://feedora.example.com/*.png", (route) =>
		route.request().url().endsWith("/chart.png")
			? route.fulfill({ path: "public/apple-touch-icon.png" })
			: route.fulfill({ status: 404 }),
	);
	const changes: unknown[] = [];
	await page.route(/\/api\/items\/\d+(\/state)?$/, (route) => {
		const request = route.request();
		const id = Number(/\/items\/(\d+)/.exec(request.url())?.[1]);
		const found = items.find((i) => i.id === id);
		if (request.method() === "PUT") {
			changes.push([id, request.postDataJSON()]);
			if (failing.includes(id)) {
				return route.fulfill({
					status: 500,
					contentType: "application/problem+json",
					json: { code: "internal", detail: "Internal error" },
				});
			}
			// As on the server, 👎 also marks read.
			const { read_via: _, ...change } = request.postDataJSON();
			if (change.feedback === -1) change.read ??= true;
			if (found) Object.assign(found, change);
			return route.fulfill({
				json: {
					read: found?.read ?? true,
					starred: found?.starred ?? false,
					picked: found?.picked ?? false,
					feedback: found?.feedback ?? null,
				},
			});
		}
		return found
			? route.fulfill({ json: found })
			: route.fulfill({
					status: 404,
					contentType: "application/problem+json",
					json: { code: "not_found", detail: "Not found" },
				});
	});
	return changes;
}

function reader(page: Page) {
	return page.getByRole("region", { name: "Article", exact: true });
}

// Its code can't be fetched when the connection drops, or once an update
// replaced it on the server.
test("the reader stays when a part of it can't load, which says so once opened", async ({
	page,
}) => {
	await page.route(
		/\/assets\/(HighlightLayer|ChatDrawer|TranslateDialog)-/,
		(route) => route.abort(),
	);
	await serveItems(page, [item(1)]);
	await page.goto("/item/1");
	const article = reader(page);
	await expect(article.getByText("Ce qui change")).toBeVisible();
	const failed = "This page couldn't load.";
	await article.getByRole("button", { name: "More actions" }).click();
	await page.getByRole("menuitem", { name: "Translate to…" }).click();
	const translate = page.getByRole("dialog", { name: "Translate to…" });
	await expect(translate.getByText(failed)).toBeVisible();
	await page.keyboard.press("Escape");
	await expect(translate).toBeHidden();
	await article.getByRole("button", { name: "Chat" }).click();
	const chat = page.getByRole("dialog", { name: "Chat" });
	await expect(chat.getByText(failed)).toBeVisible();
	await page.keyboard.press("Escape");
	await expect(article.getByText("Ce qui change")).toBeVisible();
});

test("the next article asks for nothing the app already has", async ({
	page,
}) => {
	const asked: string[] = [];
	page.on("request", (request) => {
		const { pathname } = new URL(request.url());
		if (pathname.startsWith("/api/")) asked.push(pathname);
	});
	await serveItems(page, [
		item(1, { read: true }),
		item(2, { read: true, title: "Une pause pour le vélo" }),
	]);
	await page.goto("/item/1");
	await expect(reader(page).getByText("Ce qui change")).toBeVisible();
	// The app asks for nothing more: a request under way would serve the next.
	await page.waitForLoadState("networkidle");
	asked.length = 0;

	await page.keyboard.press("j");
	await expect(
		reader(page).getByRole("heading", { level: 2, name: /Une pause/ }),
	).toBeVisible();
	await page.waitForLoadState("networkidle");

	expect(asked).toContain("/api/items/2");
	expect(asked.filter((path) => !path.startsWith("/api/items/2"))).toEqual([]);
});

test("the reader shows the article", async ({ page }) => {
	await serveItems(page, [item(1)]);
	await page.goto("/item/1");
	const article = reader(page);
	await expect(
		article.getByRole("heading", { level: 2, name: /Le noyau Linux/ }),
	).toHaveAttribute("lang", "fr");
	await expect(article).toContainText("Le Monde· also on Hacker News: Best");
	// 09:30 UTC in the app's time zone.
	await expect(article.locator("time")).toHaveText("Nov 3, 2026, 10:30 AM");
	await expect(article).toContainText("2 min read");
	await expect(
		article.getByRole("link", { name: "Discussion on Hacker News" }),
	).toHaveAttribute("href", "https://news.ycombinator.com/item?id=1");

	const body = article.locator("[lang=fr][dir=auto]").last();
	await expect(
		body.getByRole("heading", { level: 4, name: "Ce qui change" }),
	).toBeVisible();
	const notes = body.getByRole("link", { name: "La note de version" });
	await expect(notes).toHaveAttribute("target", "_blank");
	await expect(notes).toHaveAttribute("rel", "noopener noreferrer");
	await expect(body.getByRole("link", { name: "un piège" })).toHaveCount(0);
	await expect(body).toContainText('<script>alert("x")</script>');
	const image = body
		.getByRole("button", { name: "Un graphique" })
		.locator("img");
	await expect(image).toHaveAttribute(
		"src",
		"https://feedora.example.com/chart.png",
	);
	await expect(image).toHaveAttribute("width", "640");
	await expect(image).toHaveAttribute("loading", "lazy");
	await expect(image).toHaveAttribute("referrerpolicy", "no-referrer");
	await expect(body.getByRole("link", { name: "Open video" })).toHaveAttribute(
		"href",
		"https://www.youtube.com/watch?v=abc",
	);

	await expectAccessibleInBothSchemes(page, {
		include: '[aria-label="Article"]',
	});
});

test("code wider than its box is in the Tab order, code that fits isn't", async ({
	page,
}) => {
	const long = "word ".repeat(80);
	await serveItems(page, [
		item(1, { text: `\`\`\`\nshort\n\`\`\`\n\n\`\`\`\n${long}\n\`\`\`` }),
	]);
	await page.goto("/item/1");
	const blocks = reader(page).locator("pre");
	await expect(blocks).toHaveCount(2);
	// Asked for by name: Safari, unlike Chrome, doesn't do it by itself.
	await expect(blocks.nth(1)).toHaveAttribute("tabindex", "0");
	await expect(blocks.nth(0)).not.toHaveAttribute("tabindex");
});

test("on a wide window the article's lines stay at about 100 characters", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, "a wide window");
	await page.setViewportSize({ width: 2560, height: 1200 });
	await serveItems(page, [item(1)]);
	await page.goto("/item/1");
	const paragraph = reader(page).locator("[lang=fr][dir=auto] p").first();
	await expect(paragraph).toBeVisible();
	// The paragraph runs to the article's width, which is 90ch of its own
	// font (the reading width, tokens.css --measure).
	const [width, ninety] = await paragraph.evaluate((element) => {
		const probe = document.createElement("span");
		probe.style.cssText = "display:block;inline-size:90ch";
		element.append(probe);
		const reference = probe.getBoundingClientRect().width;
		probe.remove();
		return [element.getBoundingClientRect().width, reference];
	});
	expect(width).toBeCloseTo(ninety, 0);
});

test.describe("in a French browser", () => {
	test.use({ locale: "fr-FR" });

	test("dates use French conventions with English words", async ({ page }) => {
		await serveItems(page, [item(1)]);
		// English chosen as the interface language.
		await page.route("/api/settings", (route) =>
			route.fulfill({
				json: { ...DEFAULT_SETTINGS, interface_language: "en" },
			}),
		);
		await page.goto("/item/1");
		// 24-hour time, day before month.
		await expect(reader(page).locator("time")).toHaveText("3 Nov 2026, 10:30");
		await expect(page.locator("html")).toHaveAttribute("lang", "en");
	});
});

test("Skip to the article takes the keyboard past the sidebar and the list", async ({
	page,
}) => {
	await serveItems(page, [item(1)]);
	await page.goto("/item/1");
	const title = reader(page).getByRole("heading", { level: 2 });
	await expect(title).toBeVisible();
	await page.keyboard.press("Tab");
	await page.keyboard.press("Tab");
	const skip = page.getByRole("button", { name: "Skip to the article" });
	await expect(skip).toBeFocused();
	await page.keyboard.press("Enter");
	await expect(title).toBeFocused();
	// On a phone the list is hidden: the content is the article too.
	await page.getByRole("button", { name: "Skip to the content" }).focus();
	await page.keyboard.press("Enter");
	if ((page.viewportSize()?.width ?? 0) < 768)
		await expect(title).toBeFocused();
	else await expect(page.getByRole("heading", { level: 1 })).toBeFocused();
});

test("an article that can't be reached is asked for again ever more slowly, with Back and Try again meanwhile", async ({
	page,
}) => {
	await page.clock.install();
	await serveItems(page, [item(1)]);
	let isUp = false;
	let asked = 0;
	// This route alone fails: the status answers.
	await page.route("/api/items/1", (route) => {
		if (route.request().method() !== "GET") return route.fallback();
		asked++;
		return isUp ? route.fallback() : route.abort("failed");
	});
	await page.goto("/item/1");
	const article = reader(page);
	const failure = article.getByRole("alert");
	await expect(failure).toContainText("can't be reached");
	expect(asked).toBe(2);
	await page.clock.runFor(1_000);
	expect(asked).toBe(2);
	await page.clock.runFor(1_000);
	await expect.poll(() => asked).toBe(3);
	await page.clock.runFor(2_000);
	expect(asked).toBe(3);

	isUp = true;
	const again = article.getByRole("button", { name: "Try again" });
	await again.focus();
	await page.keyboard.press("Enter");
	// The button goes: its focus is on the article's title.
	await expect(
		article.getByRole("heading", { name: /Le noyau Linux/ }),
	).toBeFocused();
	await expect(failure).toHaveCount(0);
	expect(asked).toBe(4);
	await page.clock.runFor(120_000);
	expect(asked).toBe(4);
});

test("Back and Escape leave an article that is gone or still loading", async ({
	page,
}) => {
	await serveItems(page, [item(1)]);
	await page.route("/api/items/1", () => {
		// Never answered.
	});
	const list = page.getByRole("region", { name: "Articles" });
	const back = reader(page).getByRole("button", { name: "Back to the list" });
	const gone = reader(page).getByRole("heading", {
		name: "This no longer exists.",
	});
	await page.goto("/item/88888");
	await expect(gone).toBeVisible();
	await expect(
		reader(page).getByRole("button", { name: "Try again" }),
	).toHaveCount(0);
	await expectAccessibleInBothSchemes(page, {
		include: '[aria-label="Article"]',
	});
	await page.getByRole("button", { name: "Skip to the article" }).focus();
	await page.keyboard.press("Enter");
	await expect(gone).toBeFocused();
	await back.click();
	await expect(page).toHaveURL("/");
	await expect(list).toBeVisible();

	await page.goto("/item/1");
	await expect(back).toBeVisible();
	await page.keyboard.press("Escape");
	await expect(page).toHaveURL("/");
});

test("the browser tab names the open article, then the list again", async ({
	page,
}) => {
	await serveItems(page, [item(1, { title: "Linux 6.18" })]);
	await page.goto("/item/1");
	await expect(page).toHaveTitle("Linux 6.18 · Feedora");
	await page.keyboard.press("Escape");
	await expect(page).toHaveTitle("Stream · Feedora");
});

test("opening an article marks it read, and its row stays dimmed", async ({
	page,
	isMobile,
}) => {
	const changes = await serveItems(page, [
		item(1),
		item(2, { title: "Other" }),
	]);
	await page.goto("/");
	const list = page.getByRole("region", { name: "Articles" });
	await list.getByRole("link", { name: /Le noyau Linux/ }).click();
	await expect(
		reader(page).getByRole("heading", { name: /Le noyau Linux/ }),
	).toBeVisible();
	await expect
		.poll(() => changes)
		.toEqual([[1, { read: true, read_via: "open" }]]);
	if (isMobile) await page.goBack();
	const rows = list.getByRole("link");
	// The read row stays in the Unread list, without its unread dot.
	await expect(rows).toHaveCount(2);
	await expect(rows.nth(0)).not.toHaveAccessibleName(/^Unread /);
	await expect(rows.nth(1)).toHaveAccessibleName(/^Unread Other/);
});

test("an article that is already read isn't marked again", async ({ page }) => {
	const changes = await serveItems(page, [item(1, { read: true })]);
	await page.goto("/item/1");
	await expect(
		reader(page).getByRole("heading", { name: /Le noyau Linux/ }),
	).toBeVisible();
	await page.waitForLoadState("networkidle");
	expect(changes).toEqual([]);
});

test("text is a little lighter on a standard-density screen", async ({
	page,
	isMobile,
}) => {
	await serveItems(page, [item(1)]);
	await page.goto("/item/1");
	const text = reader(page).getByText("Le noyau consomme moins");
	await expect(text).toBeVisible();
	// The desktop project emulates a 1x screen, the phone a 2.625x one.
	expect(await text.evaluate((p) => getComputedStyle(p).fontWeight)).toBe(
		isMobile ? "400" : "370",
	);
});

test("the reader notes texts that aren't the full article", async ({
	page,
}) => {
	await serveItems(page, [
		item(1, { content_from: "fallback", expected_seconds: 90 }),
		item(2, { content_from: "pdf", text: null, expected_seconds: 0 }),
		item(3, { content_from: "none", text: null, expected_seconds: 0 }),
		item(4, { text_removed: true, text: null, expected_seconds: 0 }),
		item(5, { page_blocked: "paywall", expected_seconds: 10 }),
		item(6, { content_from: "fallback", page_blocked: "challenge" }),
		item(7, { content_from: "fallback", page_blocked: "region" }),
	]);
	for (const [id, note] of [
		[1, "Shortened version"],
		[2, "PDF"],
		[3, "Title only"],
		[4, "Text removed after its retention period"],
		[5, "Subscriber article: the site gives only part of it"],
		[6, "The site asked for a bot check"],
		[7, "Not available in this region"],
	] as const) {
		await page.goto(`/item/${id}`);
		// A notice: its text, then Open original as a button.
		const shown = reader(page).getByText(note, { exact: true });
		await expect(shown).toBeVisible();
		await expect(
			shown.locator("xpath=..").getByRole("link", { name: "Open original" }),
		).toHaveAttribute("href", `https://feedora.example.com/${id}`);
		// However narrow the screen, the notice fits it, its button too.
		await expect(
			shown.locator("xpath=..").getByRole("link", { name: "Open original" }),
		).toBeInViewport({ ratio: 1 });
	}
});

test("an email names its sender and is whole however short", async ({
	page,
}) => {
	const sources = [
		{
			id: 1,
			title: "Le Monde",
			comments_url: null,
			comments_site: null,
			sender: "Weekly Bytes",
		},
	];
	await serveItems(page, [
		item(1, {
			url: "mid:issue-1@news.example.com",
			sources,
			content_from: "feed",
			own_text: true,
			expected_seconds: 5,
		}),
	]);
	await page.goto("/");
	await expect(
		page.getByRole("link", { name: /Le noyau Linux/ }).first(),
	).toContainText("Le Monde · Weekly Bytes");

	await page.goto("/item/1");
	await expect(reader(page).getByText("Le Monde · Weekly Bytes")).toBeVisible();
	await expect(reader(page).getByText("Shortened version")).toHaveCount(0);
});

test("Copy copies a code block", async ({ page, context }) => {
	await context.grantPermissions(["clipboard-read", "clipboard-write"]);
	await serveItems(page, [item(1)]);
	await page.goto("/item/1");
	const copy = reader(page).getByRole("button", { name: "Copy" });
	await copy.click();
	await expect(
		reader(page).getByRole("button", { name: "Copied" }),
	).toBeVisible();
	expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
		"uname -r",
	);
});

test("an image opens full size, and Escape, Close or a click beside it closes it", async ({
	page,
	isMobile,
}) => {
	await serveItems(page, [item(1)]);
	await page.goto("/item/1");
	const open = reader(page).getByRole("button", { name: "Un graphique" });
	const viewer = page.getByRole("dialog", { name: "Un graphique" });

	await open.click();
	await expect(viewer.locator("img")).toHaveAttribute(
		"src",
		"https://feedora.example.com/chart.png",
	);
	await expect(viewer.locator("img")).toHaveAttribute(
		"referrerpolicy",
		"no-referrer",
	);
	await settled(page);
	const results = await new AxeBuilder({ page })
		.include('[role="dialog"]')
		.withTags(WCAG_TAGS)
		.analyze();
	expect(results.violations).toEqual([]);
	await page.keyboard.press("Escape");
	await expect(viewer).toBeHidden();
	// A tap doesn't focus the button.
	if (!isMobile) await expect(open).toBeFocused();

	await open.click();
	await viewer.getByRole("button", { name: "Close" }).click();
	await expect(viewer).toBeHidden();

	await open.click();
	// It renders as a transition, so it may appear a moment after the click.
	await expect(viewer).toBeVisible();
	await settled(page);
	await page.mouse.click(4, (page.viewportSize()?.height ?? 600) - 4);
	await expect(viewer).toBeHidden();
});

test("Back closes the image viewer and keeps the article open", async ({
	page,
}) => {
	await serveItems(page, [item(1)]);
	await page.goto("/");
	await page
		.getByRole("region", { name: "Articles" })
		.getByRole("link", { name: /Le noyau Linux/ })
		.click();
	const open = reader(page).getByRole("button", { name: "Un graphique" });
	const viewer = page.getByRole("dialog", { name: "Un graphique" });

	await open.click();
	await expect(viewer).toBeVisible();
	await page.goBack();
	await expect(viewer).toBeHidden();
	expect(new URL(page.url()).pathname).toBe("/item/1");
	await expect(
		reader(page).getByRole("heading", { name: /Le noyau Linux/ }),
	).toBeVisible();

	// Closing it otherwise leaves no entry behind for Back.
	await open.click();
	await expect(viewer).toBeVisible();
	await viewer.getByRole("button", { name: "Close" }).click();
	await expect(viewer).toBeHidden();
	await page.goBack();
	await expect.poll(() => new URL(page.url()).pathname).toBe("/");

	// An entry left by a reload with the viewer open doesn't keep it open.
	await page.goForward();
	await open.click();
	await expect(viewer).toBeVisible();
	await page.reload();
	await open.click();
	await viewer.getByRole("button", { name: "Close" }).click();
	await expect(viewer).toBeHidden();
	await open.click();
	await expect(viewer).toBeVisible();
	await page.goBack();
	await expect(viewer).toBeHidden();
});

/** The open image's on-screen width, and the page's pinch zoom. */
function measure(page: Page) {
	return page.evaluate(() => ({
		width: Math.round(
			document.querySelector('[role="dialog"] img')?.getBoundingClientRect()
				.width ?? 0,
		),
		pageZoom: visualViewport?.scale ?? 1,
	}));
}

test("pinching or double-tapping an open image zooms the image alone", async ({
	page,
	isMobile,
}) => {
	test.skip(!isMobile, "touch");
	await serveItems(page, [item(1)]);
	await page.goto("/item/1");
	await reader(page).getByRole("button", { name: "Un graphique" }).click();
	const viewer = page.getByRole("dialog", { name: "Un graphique" });
	const image = viewer.locator("img");
	await expect(image).toBeVisible();
	await settled(page);
	const fitted = await measure(page);

	await pinch(page, image, 40, 120);
	await expect
		.poll(() => measure(page))
		.toEqual({
			width: fitted.width * 3,
			pageZoom: 1,
		});
	// A zoomed image pans with one finger, and the drag doesn't close it.
	const before = await image.boundingBox();
	await drag(page, image, 60);
	await expect
		.poll(async () => (await image.boundingBox())?.x)
		.toBeGreaterThan(before?.x ?? 0);
	await expect(viewer).toBeVisible();

	// A pinch beyond 4× stops there; pinching in stops at the fitted size.
	await pinch(page, image, 40, 200);
	await expect
		.poll(() => measure(page))
		.toEqual({
			width: fitted.width * 4,
			pageZoom: 1,
		});
	await pinch(page, image, 200, 20);
	await expect.poll(() => measure(page)).toEqual(fitted);
	await expect(viewer).toBeVisible();

	// Fingers beside the image zoom it too.
	await pinch(page, image, 200, 400);
	await expect
		.poll(() => measure(page))
		.toEqual({
			width: fitted.width * 2,
			pageZoom: 1,
		});
	await pinch(page, image, 400, 200);
	await expect.poll(() => measure(page)).toEqual(fitted);

	// A double-tap toggles 2×.
	const box = await image.boundingBox();
	const x = (box?.x ?? 0) + (box?.width ?? 0) / 2;
	const y = (box?.y ?? 0) + (box?.height ?? 0) / 2;
	await page.touchscreen.tap(x, y);
	await page.touchscreen.tap(x, y);
	await expect
		.poll(() => measure(page))
		.toEqual({
			width: fitted.width * 2,
			pageZoom: 1,
		});
	await page.touchscreen.tap(x, y);
	await page.touchscreen.tap(x, y);
	await expect.poll(() => measure(page)).toEqual(fitted);
	await expect(viewer).toBeVisible();
});

test("Ctrl + wheel zooms an open image, and a drag pans it", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, "a mouse");
	await serveItems(page, [
		item(1, { text: "![Une carte](https://feedora.example.com/map.png)" }),
	]);
	// Larger than the screen once zoomed, so that it pans both ways.
	await page.route("https://feedora.example.com/map.png", (route) =>
		route.fulfill({ path: "public/icon-512.png" }),
	);
	await page.goto("/item/1");
	await reader(page).getByRole("button", { name: "Une carte" }).click();
	const viewer = page.getByRole("dialog", { name: "Une carte" });
	const image = viewer.locator("img");
	await expect(image).toBeVisible();
	// A drag pans it, never drags the image out, in Firefox too, which
	// ignores -webkit-user-drag.
	await expect(image).toHaveAttribute("draggable", "false");
	await settled(page);
	const fitted = await measure(page);
	const box = await image.boundingBox();
	const x = (box?.x ?? 0) + (box?.width ?? 0) / 2;
	const y = (box?.y ?? 0) + (box?.height ?? 0) / 2;

	await page.mouse.move(x, y);
	await page.keyboard.down("Control");
	await page.mouse.wheel(0, -2000);
	await page.keyboard.up("Control");
	await expect
		.poll(() => measure(page))
		.toEqual({
			width: fitted.width * 4,
			pageZoom: 1,
		});

	// A drag that ends beside the image pans it and doesn't close the viewer.
	const zoomed = await image.boundingBox();
	await page.mouse.down();
	await page.mouse.move(x + 200, y, { steps: 5 });
	await page.mouse.up();
	await expect
		.poll(async () => (await image.boundingBox())?.x)
		.toBeGreaterThan(zoomed?.x ?? 0);
	await expect(viewer).toBeVisible();
});

test("an open image zooms and moves without a drag, from the keyboard or by clicks", async ({
	page,
	isMobile,
}) => {
	await serveItems(page, [
		item(1, { text: "![Une carte](https://feedora.example.com/map.png)" }),
	]);
	await page.route("https://feedora.example.com/map.png", (route) =>
		route.fulfill({ path: "public/icon-512.png" }),
	);
	await page.goto("/item/1");
	await reader(page).getByRole("button", { name: "Une carte" }).click();
	const viewer = page.getByRole("dialog", { name: "Une carte" });
	const image = viewer.locator("img");
	await expect(image).toBeVisible();
	await settled(page);
	const fitted = await measure(page);
	const x = async () => (await image.boundingBox())?.x ?? 0;
	const y = async () => (await image.boundingBox())?.y ?? 0;

	const zoomIn = viewer.getByRole("button", { name: "Zoom in" });
	const zoomOut = viewer.getByRole("button", { name: "Zoom out" });
	// The gestures load as the viewer opens.
	await expect(async () => {
		await zoomIn.press("Enter");
		expect((await measure(page)).width).toBeGreaterThan(fitted.width);
	}).toPass();
	await zoomIn.press("Enter");
	await zoomIn.press("Enter");
	await expect
		.poll(() => measure(page))
		.toEqual({ width: fitted.width * 4, pageZoom: 1 });
	await expect(zoomIn).toBeFocused();

	// The arrows reach each corner, and stop there.
	const { width, height } = page.viewportSize() ?? { width: 0, height: 0 };
	for (let n = 0; n < 12; n++) {
		await page.keyboard.press("ArrowRight");
		await page.keyboard.press("ArrowDown");
	}
	expect(Math.round((await x()) + fitted.width * 4)).toBe(width);
	expect(Math.round((await y()) + fitted.width * 4)).toBe(height);
	for (let n = 0; n < 12; n++) {
		await page.keyboard.press("ArrowLeft");
		await page.keyboard.press("ArrowUp");
	}
	expect(Math.round(await x())).toBe(0);
	expect(Math.round(await y())).toBe(0);

	// A press on the image brings that point to the middle.
	const at = { x: Math.round(width * 0.75), y: Math.round(height * 0.75) };
	if (isMobile) await page.touchscreen.tap(at.x, at.y);
	else await page.mouse.click(at.x, at.y);
	await expect.poll(x).toBeCloseTo(width / 2 - at.x);
	expect(await y()).toBeCloseTo(height / 2 - at.y);
	await expect(viewer).toBeVisible();

	await zoomOut.press("Enter");
	await zoomOut.press("Enter");
	await expect.poll(() => measure(page)).toEqual(fitted);
	await page.keyboard.press("Escape");
	await expect(viewer).toBeHidden();
});

test("a broken image shows its alt text", async ({ page }) => {
	await serveItems(page, [
		item(1, {
			text: "Avant ![Une photo absente](https://feedora.example.com/missing.png) après",
		}),
	]);
	await page.goto("/item/1");
	const body = reader(page).locator("[lang=fr][dir=auto]").last();
	await expect(body).toHaveText("Avant Une photo absente après");
	await expect(body.locator("img, button")).toHaveCount(0);
});

test("an article that doesn't exist says so", async ({ page }) => {
	await serveItems(page, []);
	await page.goto("/item/9");
	await expect(reader(page).getByRole("alert")).toHaveText(
		"This no longer exists.",
	);
});

function toolbar(page: Page) {
	return page.getByRole("toolbar", { name: "Article actions" });
}

test("the toolbar stars, likes and dislikes the article", async ({
	page,
	isMobile,
}) => {
	const changes = await serveItems(page, [item(1, { read: true })]);
	await page.goto("/item/1");
	const bar = toolbar(page);
	const star = bar.getByRole("button", { name: "Star" });
	const like = bar.getByRole("button", { name: "Like", exact: true });
	const dislike = bar.getByRole("button", { name: "Dislike" });
	await star.click();
	await expect(star).toHaveAttribute("aria-pressed", "true");
	await like.click();
	await expect(like).toHaveAttribute("aria-pressed", "true");
	await dislike.click();
	await expect(dislike).toHaveAttribute("aria-pressed", "true");
	await expect(like).toHaveAttribute("aria-pressed", "false");
	await dislike.click();
	await expect(dislike).toHaveAttribute("aria-pressed", "false");
	await expect
		.poll(() => changes)
		.toEqual([
			[1, { starred: true }],
			[1, { feedback: 1 }],
			[1, { feedback: -1 }],
			[1, { feedback: null }],
		]);
	if (!isMobile) {
		// The list's row shows the star at once.
		const list = page.getByRole("region", { name: "Articles" });
		await expect(list.getByRole("img", { name: "Starred" })).toBeVisible();
	}
	await expect(
		reader(page).getByRole("link", { name: "Open original" }),
	).toHaveAttribute("href", "https://feedora.example.com/1");

	await page.evaluate(() => document.fonts.ready);
	const results = await new AxeBuilder({ page })
		.include('[aria-label="Article actions"]')
		.withTags(WCAG_TAGS)
		.analyze();
	expect(results.violations).toEqual([]);
});

test("a change that fails is rolled back, with a toast", async ({ page }) => {
	await serveItems(page, [item(1, { read: true })], [1]);
	await page.goto("/item/1");
	const star = toolbar(page).getByRole("button", { name: "Star" });
	await star.click();
	await expect(page.getByRole("alertdialog")).toContainText(
		"Couldn't save the change.",
	);
	await expect(star).toHaveAttribute("aria-pressed", "false");
});

test("Mark as unread keeps the article open", async ({ page, isMobile }) => {
	const changes = await serveItems(page, [item(1)]);
	await page.goto("/");
	const list = page.getByRole("region", { name: "Articles" });
	await list.getByRole("link", { name: /Le noyau Linux/ }).click();
	await expect.poll(() => changes).toHaveLength(1);
	const more = reader(page).getByRole("button", { name: "More actions" });
	await more.click();
	await page.getByRole("menuitem", { name: "Mark as unread" }).click();
	await expect
		.poll(() => changes)
		.toEqual([
			[1, { read: true, read_via: "open" }],
			[1, { read: false }],
		]);
	await expect(
		reader(page).getByRole("heading", { name: /Le noyau Linux/ }),
	).toBeVisible();
	await more.click();
	await expect(
		page.getByRole("menuitem", { name: "Mark as read" }),
	).toBeVisible();
	await page.keyboard.press("Escape");
	// On the phone, the list is behind the reader; going back to it opens the
	// article again, which marks it read.
	if (!isMobile) {
		await expect(list.getByRole("link")).toHaveAccessibleName(/^Unread /);
	}
});

test("Mark as unread on an article that was already read keeps it unread", async ({
	page,
}) => {
	const changes = await serveItems(page, [item(1, { read: true })]);
	await page.goto("/item/1");
	const more = reader(page).getByRole("button", { name: "More actions" });
	await more.click();
	await page.getByRole("menuitem", { name: "Mark as unread" }).click();
	await expect.poll(() => changes).toEqual([[1, { read: false }]]);
	await page.waitForLoadState("networkidle");
	expect(changes).toEqual([[1, { read: false }]]);
	await more.click();
	await expect(
		page.getByRole("menuitem", { name: "Mark as read" }),
	).toBeVisible();
});

test("the keyboard opens the menu on its first or last item, and Escape returns", async ({
	page,
}) => {
	await serveItems(page, [item(1)]);
	await page.goto("/item/1");
	const more = reader(page).getByRole("button", { name: "More actions" });
	await more.focus();
	await page.keyboard.press("Enter");
	await expect(
		page.getByRole("menuitem", { name: "Mark as unread" }),
	).toBeFocused();
	await page.keyboard.press("Escape");
	await expect(page.getByRole("menu")).toBeHidden();
	await expect(more).toBeFocused();
	await page.keyboard.press("ArrowUp");
	await expect(page.getByRole("menuitem").last()).toBeFocused();
	// An item that acts here: the menu gives the focus back.
	await page.keyboard.press("Home");
	await page.keyboard.press("Enter");
	await expect(page.getByRole("menu")).toBeHidden();
	await expect(more).toBeFocused();
});

test("the ⋯ menu groups its actions, without Settings or Edit topics", async ({
	page,
}) => {
	await serveItems(page, [item(1)]);
	await page.goto("/item/1");
	await reader(page).getByRole("button", { name: "More actions" }).click();
	const menu = page.getByRole("menu");
	await expect(menu.getByRole("menuitem")).toHaveText([
		"Mark as unread",
		"Pick for the next digest",
		"Share",
		"Copy as Markdown",
		"More like this",
		"Why this article?",
		"Translate to English",
		"Translate to…",
		"Re-fetch article",
	]);
	// About the article, what Feedora knows of it, what changes its text.
	await expect(menu.getByRole("separator")).toHaveCount(2);
});

test("a slow count holds back no change, and is read once they are done", async ({
	page,
}) => {
	const changes = await serveItems(page, [item(1), item(2, { title: "Two" })]);
	let isHeld = false;
	let release = () => {};
	const held = new Promise<void>((resolve) => {
		release = resolve;
	});
	let counts = 0;
	await page.route(isStatus, async (route) => {
		counts += 1;
		if (isHeld) await held;
		await route.fulfill({ json: status() }).catch(() => {});
	});
	await page.goto("/item/1");
	const star = toolbar(page).getByRole("button", { name: "Star" });
	await expect(star).toBeVisible();
	await expect.poll(() => changes.length).toBe(1);
	isHeld = true;
	const before = counts;
	await star.click();
	await expect.poll(() => changes.length).toBe(2);
	// The counts are on their way: the next changes don't wait for them.
	await expect.poll(() => counts).toBeGreaterThan(before);
	await star.click();
	await expect.poll(() => changes.length).toBe(3);
	release();
	expect(changes.slice(1)).toEqual([
		[1, { starred: true }],
		[1, { starred: false }],
	]);
});

test("an article opened again is read again after another device changed it", async ({
	page,
}) => {
	const items = [item(1), item(2, { title: "Two", read: true })];
	const changes = await serveItems(page, items);
	await page.goto("/item/1");
	const bar = toolbar(page);
	await expect.poll(() => changes).toHaveLength(1);
	await page.keyboard.press("j");
	await expect(
		reader(page).getByRole("heading", { name: "Two" }),
	).toBeVisible();

	// Another device starred it and marked it unread.
	Object.assign(items[0] ?? {}, { read: false, starred: true });
	await page.keyboard.press("k");
	await expect(bar.getByRole("button", { name: "Star" })).toHaveAttribute(
		"aria-pressed",
		"true",
	);
	await expect
		.poll(() => changes.slice(1))
		.toEqual([[1, { read: true, read_via: "open" }]]);
	// Its row follows, though its list wasn't loaded again.
	await expect(
		page
			.locator("li[data-id='1']")
			.getByRole("img", { name: "Starred", includeHidden: true }),
	).toHaveCount(1);
});

test("marking read on opening keeps what the load brings", async ({ page }) => {
	const items = [item(1), item(2, { title: "Two", read: true })];
	const changes = await serveItems(page, items);
	await page.goto("/item/1");
	const bar = toolbar(page);
	await expect.poll(() => changes).toHaveLength(1);
	await reader(page).getByRole("button", { name: "More actions" }).click();
	await page.getByRole("menuitem", { name: "Mark as unread" }).click();
	await expect.poll(() => changes).toHaveLength(2);
	// The change is sent before the menu closes, and an open menu takes the key.
	await expect(page.getByRole("menu")).toHaveCount(0);
	await page.keyboard.press("j");
	await expect(
		reader(page).getByRole("heading", { name: "Two" }),
	).toBeVisible();

	// Starred on another device; the answer of the next load comes late, from
	// before the opening marks the article read.
	Object.assign(items[0] ?? {}, { starred: true });
	const answer = { ...items[0] };
	let release = () => {};
	const held = new Promise<void>((resolve) => {
		release = resolve;
	});
	await page.route(/\/api\/items\/1$/, async (route) => {
		await held;
		await route.fulfill({ json: answer }).catch(() => {});
	});
	await page.keyboard.press("k");
	await expect.poll(() => changes).toHaveLength(3);
	expect(changes[2]).toEqual([1, { read: true, read_via: "open" }]);
	release();
	await expect(bar.getByRole("button", { name: "Star" })).toHaveAttribute(
		"aria-pressed",
		"true",
	);
	await reader(page).getByRole("button", { name: "More actions" }).click();
	await expect(
		page.getByRole("menuitem", { name: "Mark as unread" }),
	).toBeVisible();
});

test("without a connection, a change is rolled back without a toast", async ({
	page,
}) => {
	const changes = await serveItems(page, [item(1, { read: true })]);
	await page.goto("/item/1");
	const star = toolbar(page).getByRole("button", { name: "Star" });
	await expect(star).toBeVisible();
	await goOffline(page);
	await star.click();
	// The banner says why.
	await expect(page.getByText("Can't reach Feedora")).toBeVisible();
	await expect(star).toHaveAttribute("aria-pressed", "false");
	await goOnline(page);
	await expect(page.getByRole("alertdialog")).toHaveCount(0);
	expect(changes).toEqual([]);
});

test("Share copies the original's link without a share sheet", async ({
	page,
	context,
}) => {
	await context.grantPermissions(["clipboard-read", "clipboard-write"]);
	await page.addInitScript(() => {
		Object.defineProperty(Navigator.prototype, "share", { value: undefined });
	});
	await serveItems(page, [item(1, { read: true })]);
	await page.goto("/item/1");
	await reader(page).getByRole("button", { name: "More actions" }).click();
	await page.getByRole("menuitem", { name: "Share" }).click();
	await expect(page.getByRole("alertdialog")).toContainText("Link copied");
	expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
		"https://feedora.example.com/1",
	);
});

for (const [error, copies] of [
	["NotAllowedError", true],
	["AbortError", false],
] as const) {
	test(`Share ${copies ? "copies the link when the sheet can't open" : "does nothing once closed"}`, async ({
		page,
		context,
	}) => {
		await context.grantPermissions(["clipboard-read", "clipboard-write"]);
		await page.addInitScript((name) => {
			Object.assign(window, { shares: 0 });
			Navigator.prototype.share = () => {
				Object.assign(window, { shares: 1 });
				return Promise.reject(new DOMException("no", name));
			};
		}, error);
		await serveItems(page, [item(1, { read: true })]);
		await page.goto("/item/1");
		await reader(page).getByRole("button", { name: "More actions" }).click();
		await page.getByRole("menuitem", { name: "Share" }).click();
		await expect.poll(() => page.evaluate(() => Object(window).shares)).toBe(1);
		if (copies)
			await expect(page.getByRole("alertdialog")).toContainText("Link copied");
		else {
			await settled(page);
			await expect(page.getByRole("alertdialog")).toHaveCount(0);
		}
	});
}

test("Copy as Markdown copies the article for a notes app", async ({
	page,
	context,
}) => {
	await context.grantPermissions(["clipboard-read", "clipboard-write"]);
	await serveItems(page, [
		item(1, {
			read: true,
			author: "Ada",
			text: "Intro.\n\n![Chart](https://feedora.example.com/c.png#feedora-size=640x480)",
		}),
	]);
	await page.goto("/item/1");
	await reader(page).getByRole("button", { name: "More actions" }).click();
	await page.getByRole("menuitem", { name: "Copy as Markdown" }).click();
	await expect(page.getByRole("alertdialog")).toContainText(
		"Copied as Markdown",
	);
	expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
		"# Le noyau Linux 6.18 améliore la gestion de l'énergie\n\n" +
			"[Le Monde](https://feedora.example.com/1) · 2026-11-03 · Ada\n\n" +
			"Intro.\n\n![Chart](https://feedora.example.com/c.png)\n",
	);
});

test("More like this lists the nearest articles, and Previous and Next follow them", async ({
	page,
	isMobile,
}) => {
	const second = item(2, { title: "Linux 6.17" });
	const third = item(3, { title: "Le noyau et l'énergie" });
	await serveItems(page, [
		item(1, { read: true, title: "Linux 6.18" }),
		second,
		third,
	]);
	await page.route("**/api/items/1/similar", (route) =>
		route.fulfill({ json: { items: [row(second), row(third)] } }),
	);
	await page.goto("/item/1");
	await reader(page).getByRole("button", { name: "More actions" }).click();
	await page.getByRole("menuitem", { name: "More like this" }).click();
	await expect(page).toHaveURL(/\/similar\/1$/);
	const list = page.getByRole("region", { name: "Articles" });
	await expect(list.getByRole("heading", { level: 1 })).toHaveText(
		"Like: Linux 6.18",
	);
	await expect(page).toHaveTitle("Like: Linux 6.18 · Feedora");
	await expect(list.getByRole("link")).toHaveText([
		/Linux 6\.17/,
		/Le noyau et l'énergie/,
	]);
	// No Unread | All, no order.
	await expect(list.getByRole("radiogroup")).toHaveCount(0);
	await expect(list.getByRole("button", { name: /Order/ })).toHaveCount(0);
	await settled(page);
	await expectAccessibleInBothSchemes(page);

	await list.getByRole("link", { name: /Linux 6\.17/ }).click();
	const heading = reader(page).getByRole("heading", { level: 2 });
	await expect(heading).toHaveText("Linux 6.17");
	await expect(page).toHaveURL(/\/similar\/1\/item\/2$/);
	if (!isMobile) {
		await toolbar(page).getByRole("button", { name: "Next article" }).click();
		await expect(heading).toHaveText("Le noyau et l'énergie");
		await expect(page).toHaveURL(/\/similar\/1\/item\/3$/);
	}
});

test("More like this says when there are no similar articles", async ({
	page,
}) => {
	await serveItems(page, [item(1, { read: true })]);
	await page.route("**/api/items/1/similar", (route) =>
		route.fulfill({ json: { items: [] } }),
	);
	await page.goto("/similar/1");
	await expect(
		page.getByRole("region", { name: "Articles" }).getByRole("status"),
	).toHaveText("No similar articles yet.");
});

test("Why this article? gives the reasons in plain words, from ⋯ or y", async ({
	page,
	isMobile,
}) => {
	await serveItems(page, [item(1, { read: true })]);
	let asked = 0;
	await page.route("**/api/items/1/why", (route) => {
		asked += 1;
		return route.fulfill({
			json: {
				trained: true,
				reasons: [
					{
						kind: "content",
						raises: true,
						topic: null,
						source: null,
						articles: [
							{ id: 2, title: "Linux 6.17 est sorti" },
							{ id: 3, title: "Le noyau et l'énergie" },
						],
					},
					{
						kind: "topic",
						raises: true,
						topic: { id: 1, name: "Security" },
						source: null,
						articles: [],
					},
					{
						kind: "source",
						raises: false,
						topic: null,
						source: { id: 1, title: "Le Monde" },
						articles: [],
					},
				],
			},
		});
	});
	await page.goto("/item/1");
	await reader(page).getByRole("button", { name: "More actions" }).click();
	await page.getByRole("menuitem", { name: "Why this article?" }).click();
	const dialog = page.getByRole("dialog", { name: "Why this article?" });
	const reasons = dialog.locator("ul").first().locator(":scope > li");
	await expect(reasons).toHaveCount(3);
	await expect(reasons.nth(0)).toContainText(
		"Similar to 2 articles that interested you",
	);
	await expect(reasons.nth(0).getByRole("listitem")).toHaveText([
		"Linux 6.17 est sorti",
		"Le noyau et l'énergie",
	]);
	await expect(reasons.nth(1)).toHaveText("Matches Security");
	await expect(reasons.nth(2)).toHaveText(
		"From Le Monde, which counts against it",
	);
	await settled(page);
	await expectAccessibleInBothSchemes(page);
	await dialog.getByRole("button", { name: "Close" }).click();
	await expect(dialog).toBeHidden();
	if (isMobile) return;
	// Asked again each time it opens: the ranking changes with every 👍/👎.
	await page.keyboard.press("y");
	await expect(dialog).toBeVisible();
	await expect(reasons).toHaveCount(3);
	expect(asked).toBe(2);
	await page.keyboard.press("Escape");
	await expect(dialog).toBeHidden();
});

test("Why this article? says when there are no reasons yet", async ({
	page,
}) => {
	await serveItems(page, [item(1, { read: true })]);
	await page.route("**/api/items/1/why", (route) =>
		route.fulfill({ json: { trained: false, reasons: [] } }),
	);
	await page.goto("/item/1");
	await reader(page).getByRole("button", { name: "More actions" }).click();
	await page.getByRole("menuitem", { name: "Why this article?" }).click();
	await expect(
		page.getByRole("dialog", { name: "Why this article?" }),
	).toContainText("No reasons for this article yet.");
});

test("the reader sends the reading time when hidden and when closed", async ({
	page,
}) => {
	await serveItems(page, [item(1)]);
	const sent: unknown[] = [];
	await page.route("/api/items/*/reading-time", (route) => {
		const request = route.request();
		sent.push([request.url(), request.postDataJSON()]);
		return route.fulfill({ status: 204 });
	});
	await page.clock.install();
	await page.goto("/");
	await page
		.getByRole("region", { name: "Articles" })
		.getByRole("link", { name: /Le noyau Linux/ })
		.click();
	await expect(reader(page).getByRole("heading", { level: 2 })).toBeVisible();
	await page.clock.runFor(30_000);
	// Switching tabs or apps.
	await page.evaluate(() => {
		for (const state of ["hidden", "visible"]) {
			Object.defineProperty(document, "visibilityState", {
				configurable: true,
				get: () => state,
			});
			document.dispatchEvent(new Event("visibilitychange"));
		}
	});
	const url = /\/api\/items\/1\/reading-time$/;
	await expect
		.poll(() => sent)
		.toEqual([[expect.stringMatching(url), { seconds: 30 }]]);
	await page.clock.runFor(12_000);
	await page.goBack();
	await expect(reader(page).getByRole("heading", { level: 2 })).toBeHidden();
	await expect
		.poll(() => sent)
		.toEqual([
			[expect.stringMatching(url), { seconds: 30 }],
			[expect.stringMatching(url), { seconds: 12 }],
		]);
});

test("Re-fetch article shows the new text, and a failure keeps the old one", async ({
	page,
}) => {
	await serveItems(page, [item(1, { read: true })]);
	let answer: "ok" | "fail" = "ok";
	await page.route(/\/api\/items\/1\/refetch$/, (route) =>
		answer === "ok"
			? route.fulfill({
					json: item(1, { text: "Le texte relu.", expected_seconds: 1 }),
				})
			: route.fulfill({
					status: 502,
					contentType: "application/problem+json",
					json: { code: "page_unavailable", detail: "No text" },
				}),
	);
	await page.goto("/item/1");
	const more = reader(page).getByRole("button", { name: "More actions" });
	await more.click();
	// Only the page's text is shown, and the feed has none of its own.
	await expect(
		page.getByRole("menuitem", { name: "Use feed text" }),
	).toHaveCount(0);
	await page.getByRole("menuitem", { name: "Re-fetch article" }).click();
	await expect(reader(page)).toContainText("Le texte relu.");
	// The article stays read, as the reader had it.
	await more.click();
	await expect(
		page.getByRole("menuitem", { name: "Mark as unread" }),
	).toBeVisible();

	answer = "fail";
	await page.getByRole("menuitem", { name: "Re-fetch article" }).click();
	await expect(page.getByRole("alertdialog")).toContainText(
		"Couldn't re-fetch the article",
	);
	await expect(reader(page)).toContainText("Le texte relu.");
});

// A Show HN story with a write-up and a link, as its own source brought it.
const POST: Partial<Item> = {
	title: "Show HN: Ferry, folder copies that check themselves",
	url: "https://github.com/example/ferry",
	author: "ada",
	lang: "en",
	sources: [
		{
			id: 2,
			title: "Hacker News: Best",
			comments_url: "https://news.ycombinator.com/item?id=1",
			comments_site: "Hacker News",
		},
	],
	text: "I kept losing track of my backups.",
	content_from: "feed",
	has_feed_text: true,
	own_text: true,
	hacker_news: {
		author: "ada",
		posted_at: null,
		text: "post",
		link: "not_loaded",
	},
};

test("a Hacker News post says so, and its page loads under it", async ({
	page,
}) => {
	await serveItems(page, [item(1, POST)]);
	let answer: "fail" | "ok" = "fail";
	await page.route("/api/items/1/summary/size", (route) =>
		route.fulfill({
			json: { tokens: answer === "ok" ? 1631 : 352, cost: null },
		}),
	);
	await page.route(/\/api\/items\/1\/refetch$/, (route) =>
		answer === "ok"
			? route.fulfill({
					json: item(1, {
						...POST,
						text: `${POST.text}\n\n[Article · github.com](${POST.url})\n\nFerry copies a folder over SSH.`,
						content_from: "page",
						own_text: false,
						hacker_news: {
							author: "ada",
							posted_at: null,
							text: "both",
							link: null,
						},
					}),
				})
			: route.fulfill({
					status: 502,
					contentType: "application/problem+json",
					json: { code: "page_unavailable", detail: "No text" },
				}),
	);
	await page.goto("/item/1");
	const article = reader(page);
	const own = article.getByRole("heading", { name: "Hacker News post by ada" });
	const loaded = article.getByRole("heading", {
		name: "Article from github.com",
	});
	await expect(own).toBeVisible();
	await expect(loaded).toHaveCount(0);
	await expect(article).not.toContainText("Shared by");
	await expect(article).toContainText("Links to github.com");
	await expect(article).toContainText("The page isn't loaded");
	await expectAccessibleInBothSchemes(page, {
		include: '[aria-label="Article"]',
	});

	const load = article.getByRole("button", { name: "Load page" });
	await load.click();
	await expect(page.getByRole("alertdialog")).toContainText(
		"The page couldn't be read",
	);
	await expect(load).toBeVisible();
	await expect(article).toContainText("about 352 tokens");

	answer = "ok";
	await load.click();
	await expect(loaded).toBeVisible();
	await expect(own).toBeVisible();
	await expect(article).toContainText("I kept losing track of my backups.");
	await expect(article).toContainText("Ferry copies a folder over SSH.");
	await expect(article).toContainText("about 1,631 tokens");
	await expect(load).toHaveCount(0);
	await expect(
		article.getByRole("heading", { level: 2, name: /Ferry/ }),
	).toBeFocused();
	await expectAccessibleInBothSchemes(page, {
		include: '[aria-label="Article"]',
	});
});

test("a link-only Hacker News story names its page and who shared it", async ({
	page,
}) => {
	const link = { ...POST, own_text: false, has_feed_text: false };
	await serveItems(page, [
		item(1, {
			...link,
			content_from: "page",
			hacker_news: {
				author: "ada",
				posted_at: "2026-11-02T08:00:00Z",
				text: "page",
				link: null,
			},
		}),
		item(2, {
			...link,
			text: null,
			expected_seconds: 0,
			content_from: "none",
			hacker_news: {
				author: "ada",
				posted_at: null,
				text: null,
				link: "unreadable",
			},
		}),
		item(3, {
			...POST,
			expected_seconds: 2,
			hacker_news: {
				author: "ada",
				posted_at: null,
				text: "post",
				link: "unreadable",
			},
		}),
	]);
	await page.goto("/item/1");
	const article = reader(page);
	await expect(
		article.getByRole("heading", { name: "Article from github.com" }),
	).toBeVisible();
	await expect(article).toContainText("Shared by ada");
	await expect(article).not.toContainText("Links to");
	// When it was posted, not when it reached the front page.
	await expect(article.locator("time")).toHaveText("Nov 2, 2026, 9:00 AM");

	await page.goto("/item/2");
	await expect(article).toContainText("The page couldn't be read");
	await expect(article).toContainText("Shared by ada");
	await expect(article).not.toContainText("Title only");
	await expect(article.getByRole("button", { name: "Load page" })).toHaveCount(
		0,
	);

	// A saved post's own text, whose page refused.
	await page.goto("/item/3");
	await expect(article).toContainText("I kept losing track of my backups.");
	await expect(article).toContainText("The page couldn't be read");
	await expect(article).not.toContainText("Shortened version");
	await expect(
		article.getByRole("article").getByRole("link", { name: "Open original" }),
	).toHaveCount(1);
});

test("Use feed text shows the feed's own text", async ({ page }) => {
	await serveItems(page, [item(1, { read: true, has_feed_text: true })]);
	await page.route(/\/api\/items\/1\/use-feed-text$/, (route) =>
		route.fulfill({
			json: item(1, {
				text: "Le texte du flux.",
				content_from: "feed",
				text_removed: false,
				page_blocked: null,
				has_feed_text: true,
				own_text: false,
				media: null,
				expected_seconds: 1,
			}),
		}),
	);
	await page.goto("/item/1");
	await reader(page).getByRole("button", { name: "More actions" }).click();
	await page.getByRole("menuitem", { name: "Use feed text" }).click();
	await expect(reader(page)).toContainText("Le texte du flux.");
});

test("the toolbar's Previous and Next go through the list", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, "the phone has its own bar");
	await serveItems(page, [
		item(1, { title: "First" }),
		item(2, { title: "Second" }),
	]);
	await page.goto("/");
	await page
		.getByRole("region", { name: "Articles" })
		.getByRole("link", { name: /First/ })
		.click();
	const bar = toolbar(page);
	const heading = reader(page).getByRole("heading", { level: 2 });
	const previous = bar.getByRole("button", { name: "Previous article" });
	const next = bar.getByRole("button", { name: "Next article" });
	await expect(previous).toBeDisabled();
	await next.click();
	await expect(heading).toHaveText("Second");
	await expect(page).toHaveURL(/\/item\/2$/);
	await expect(next).toBeDisabled();
	// Next is disabled at the end of the list: Previous takes the focus.
	await expect(previous).toBeFocused();
	await expect(reader(page).getByRole("status")).toHaveText("Second");
	await page.keyboard.press("Enter");
	await expect(heading).toHaveText("First");
	await expect(previous).toBeDisabled();
	await expect(next).toBeFocused();
	await next.hover();
	await expect(page.getByRole("tooltip")).toHaveText("Next article · j");
});

test("beside Previous and Next, the unread articles left in the view", async ({
	page,
}) => {
	const items = [
		item(1, { title: "First" }),
		item(2, { title: "Second" }),
		item(3, { title: "Third" }),
	];
	const changes = await serveItems(page, items);
	// The server's unread count follows the article states changed.
	await page.route(isStatus, (route) => {
		const read = new Map<number, boolean>();
		for (const [id, change] of changes as [number, { read?: boolean }][]) {
			if (change.read !== undefined) read.set(id, change.read);
		}
		const unread = items.filter((i) => !read.get(i.id)).length;
		return route.fulfill({
			json: status({
				unread: {
					stream: unread,
					today: 0,
					sources: [],
					saved: [],
					topics: [],
					categories: [],
					trends: [],
				},
			}),
		});
	});
	await page.goto("/");
	await page
		.getByRole("region", { name: "Articles" })
		.getByRole("link", { name: /First/ })
		.click();
	// Opening the article marked it read.
	await expect(reader(page).getByText("2 left")).toBeVisible();
	await expect(
		reader(page).getByText("2 unread articles left in Stream"),
	).toBeAttached();
	await reader(page).getByRole("button", { name: "Next article" }).click();
	await expect(reader(page).getByText("1 left")).toBeVisible();
	await expect(
		reader(page).getByText("1 unread article left in Stream"),
	).toBeAttached();
	await reader(page).getByRole("button", { name: "Next article" }).click();
	await expect(reader(page).getByText("All read")).toBeVisible();
	await reader(page).getByRole("button", { name: "More actions" }).click();
	await page.getByRole("menuitem", { name: "Mark as unread" }).click();
	await expect(reader(page).getByText("1 left")).toBeVisible();
	expect(
		await new AxeBuilder({ page }).withTags(WCAG_TAGS).analyze(),
	).toHaveProperty("violations", []);
});

// An iPad in portrait: no room for the list beside a 40rem reader, so the
// reader shows alone, and its toolbar fits it.
test("on a narrow tablet, the reader shows alone and its toolbar fits", async ({
	page,
}) => {
	await page.setViewportSize({ width: 768, height: 800 });
	await serveItems(page, [item(1, { title: "First" })]);
	await page.goto("/item/1");
	const toolbar = reader(page).getByRole("toolbar", {
		name: "Article actions",
	});
	await expect(toolbar.getByRole("button", { name: "Focus" })).toBeVisible();
	await expect(
		toolbar.getByRole("button", { name: "Back to the list" }),
	).toBeVisible();
	for (const control of await toolbar
		.locator("a:visible, button:visible")
		.all()) {
		await expect(control).toBeInViewport({ ratio: 1 });
	}
	// Nothing to scroll sideways.
	expect(
		await reader(page).evaluate((pane) => pane.scrollWidth - pane.clientWidth),
	).toBe(0);
});

test("a source named by one long word wraps in the reader", async ({
	page,
}) => {
	await page.setViewportSize({ width: 412, height: 860 });
	const title = "feedora.example.com/".repeat(12);
	await serveItems(page, [
		item(1, {
			sources: [{ id: 9, title, comments_url: null, comments_site: null }],
		}),
	]);
	await page.goto("/item/1");
	await expect(reader(page).getByText(title)).toBeVisible();
	expect(
		await reader(page).evaluate((pane) => pane.scrollWidth - pane.clientWidth),
	).toBe(0);
});

test("an article unstarred in the reader leaves Starred at once, beside the reader too", async ({
	page,
	isMobile,
}) => {
	const changes = await serveItems(page, [
		item(1, { title: "First", starred: true }),
		item(2, { title: "Second", starred: true }),
	]);
	await page.goto("/starred");
	const list = page.getByRole("region", { name: "Articles" });
	const rows = list.getByRole("link");
	await rows.first().click();
	await expect(reader(page).getByRole("heading", { level: 2 })).toHaveText(
		"First",
	);
	// Starred rows show no star: every one of them is starred.
	await expect(list.getByRole("img", { name: "Starred" })).toHaveCount(0);
	const star = page.getByRole("button", { name: "Star", exact: true });
	await star.click();
	await expect(star).toHaveAttribute("aria-pressed", "false");
	if (!isMobile) {
		// Split view: its row leaves the list beside it at once, while the
		// reader keeps the article.
		await expect(rows).toHaveText([/^Second/]);
		await expect(reader(page).getByRole("heading", { level: 2 })).toHaveText(
			"First",
		);
		// Starring it again brings its row back in place.
		await star.click();
		await expect(star).toHaveAttribute("aria-pressed", "true");
		await expect(rows).toHaveText([/^First/, /^Second/]);
		await star.click();
		await expect(rows).toHaveText([/^Second/]);
	}
	// Previous and Next still step from its place.
	await page.getByRole("button", { name: "Next article" }).click();
	await expect(reader(page).getByRole("heading", { level: 2 })).toHaveText(
		"Second",
	);
	if (!isMobile) await expect(rows).toHaveText([/^Second/]);
	await expect(
		page.getByRole("button", { name: "Previous article" }),
	).toBeDisabled();
	// Back returns to the list, without the unstarred article.
	await page.goBack();
	await expect(page).toHaveURL("/starred");
	await expect(rows).toHaveText([/^Second/]);
	expect(changes).toContainEqual([1, { starred: false }]);
});

test("Starred shows no unread articles left", async ({ page }) => {
	await serveItems(page, [item(1, { title: "First", starred: true })]);
	await page.goto("/starred/item/1");
	await expect(reader(page).getByRole("heading", { level: 2 })).toHaveText(
		"First",
	);
	await expect(reader(page).getByText(/ left$|All read/)).toHaveCount(0);
});

test("every bar keeps its buttons 8 px from its edges", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, "the phone's bars line up in their own test");
	await serveItems(page, [item(1)]);
	await page.goto("/item/1");
	const list = page.getByRole("region", { name: "Articles" });
	const bars = [
		{
			bar: list.locator("header"),
			first: list.getByRole("button", { name: "Hide sidebar" }),
			last: list.getByRole("button", { name: "List actions" }),
		},
		{
			bar: toolbar(page),
			// Back where the list's sidebar button is, ⋯ last.
			first: toolbar(page).getByRole("button", { name: "Back to the list" }),
			last: toolbar(page).getByRole("button", { name: "More actions" }),
		},
	];
	for (const { bar, first, last } of bars) {
		const [b, f, l] = await Promise.all(
			[bar, first, last].map((locator) => locator.boundingBox()),
		);
		if (!b || !f || !l) throw new Error("not laid out");
		expect(f.x - b.x).toBe(8);
		expect(b.x + b.width - (l.x + l.width)).toBe(8);
		expect(b.height).toBe(52);
	}
});

test("the wide bar shows the title once it scrolls away, and pressing it scrolls back up", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, "the phone's top bar has its own test");
	await serveItems(page, [
		item(1, { title: "A long title", text: TEXT.repeat(8) }),
	]);
	await page.goto("/item/1");
	const bar = toolbar(page);
	const toTop = bar.getByRole("button", {
		name: "A long title, back to the top",
	});
	await expect(reader(page).getByRole("heading", { level: 2 })).toBeVisible();
	await expect(toTop).toBeHidden();
	await reader(page).evaluate((pane) => pane.scrollTo(0, 400));
	await expect(toTop).toBeVisible();
	await toTop.click();
	await expect
		.poll(() => reader(page).evaluate((pane) => pane.scrollTop))
		.toBe(0);
	await expect(toTop).toBeHidden();
});

test("Back to the top shows in a long article scrolled back up, above the phone's bottom bar", async ({
	page,
	isMobile,
}) => {
	await serveItems(page, [
		item(1, { title: "A long title", text: TEXT.repeat(30) }),
	]);
	await page.goto("/item/1");
	const pane = reader(page);
	const title = pane.getByRole("heading", { level: 2 });
	await expect(title).toBeVisible();
	const scroll = (heights: number) =>
		pane.evaluate(
			(element, to) =>
				new Promise<void>((done) => {
					element.addEventListener("scroll", () => done(), { once: true });
					element.scrollTo(0, Math.round(to * element.clientHeight));
				}),
			heights,
		);
	// Once its text shows: the title comes first, from the list.
	await expect
		.poll(() => pane.evaluate((e) => e.scrollHeight / e.clientHeight))
		.toBeGreaterThan(3.5);
	// Exact: the bar's title is "A long title, back to the top".
	const toTop = pane.getByRole("button", {
		name: "Back to the top",
		exact: true,
	});
	await scroll(3);
	await expect(toTop).toBeHidden();
	// Any scroll up past the first height shows it, far from the end too.
	await scroll(1.6);
	await expect(toTop).toBeVisible();
	if (isMobile) {
		// Clear of the bottom bar, which came back on the same scroll up.
		const bottom = page.getByRole("toolbar", { name: "Article actions" });
		await expect
			.poll(async () => {
				const [button, bar] = await Promise.all([
					toTop.boundingBox(),
					bottom.boundingBox(),
				]);
				return button && bar ? bar.y - (button.y + button.height) : null;
			})
			.toBe(16);
	}
	await expectAccessibleInBothSchemes(page);
	await toTop.click();
	await expect.poll(() => pane.evaluate((e) => e.scrollTop)).toBe(0);
	await expect(title).toBeFocused();
	await expect(toTop).toBeHidden();
});

test("a narrow reader pane moves Summarize, Chat, Listen and Open original into ⋯", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, "the phone has its bottom bar");
	await serveItems(page, [item(1)]);
	await page.goto("/item/1");
	const bar = toolbar(page);
	await expect(bar.getByRole("button", { name: "Summarize" })).toBeVisible();
	await expect(bar.getByRole("link", { name: "Open original" })).toBeVisible();

	// The layout keeps a reader at 40rem or more; a large text size or a
	// zoomed page can still leave it narrower, as a 520 px pane here.
	await reader(page).evaluate((pane) => {
		pane.style.inlineSize = "520px";
	});
	await expect(bar.getByRole("button", { name: "Summarize" })).toHaveCount(0);
	await expect(bar.getByRole("button", { name: "Chat" })).toHaveCount(0);
	await expect(bar.getByRole("link", { name: "Open original" })).toHaveCount(0);
	// Star, 👍 and 👎 stay, at their full size, and the bar doesn't overflow.
	await expect(bar.getByRole("button", { name: "Star" })).toBeVisible();
	const { scrollWidth, clientWidth } = await bar.evaluate((element) => ({
		scrollWidth: element.scrollWidth,
		clientWidth: element.clientWidth,
	}));
	expect(scrollWidth).toBe(clientWidth);
	await bar.getByRole("button", { name: "More actions" }).click();
	const menu = page.getByRole("menu");
	await expect(menu.getByRole("menuitem").first()).toHaveText("Summarize");
	await expect(menu.getByRole("menuitem", { name: "Chat" })).toBeVisible();
	await expect(
		menu.getByRole("menuitem", { name: "Open original" }),
	).toHaveAttribute("href", "https://feedora.example.com/1");
	// A link among the items looks like them: no link color, no underline.
	const looks = (name: RegExp) =>
		menu.getByRole("menuitem", { name }).evaluate((element) => {
			const style = getComputedStyle(element);
			return [style.color, style.textDecorationLine];
		});
	expect(await looks(/^Open original$/)).toEqual(await looks(/^Mark as/));
	await expectAccessibleInBothSchemes(page, { include: '[role="menu"]' });
	await page.keyboard.press("Escape");

	// Wide again, the buttons come back and ⋯ holds only its own items.
	await reader(page).evaluate((pane) => {
		pane.style.inlineSize = "";
	});
	await expect(bar.getByRole("button", { name: "Summarize" })).toBeVisible();
	await bar.getByRole("button", { name: "More actions" }).click();
	await expect(
		page.getByRole("menu").getByRole("menuitem", { name: "Summarize" }),
	).toHaveCount(0);
});

test.describe("on the phone", () => {
	test.skip(({ isMobile }) => !isMobile, "the phone's bars");

	test("Previous and Next go through the list, and Back closes the reader", async ({
		page,
	}) => {
		const changes = await serveItems(page, [
			item(1, { title: "First" }),
			item(2, { title: "Second" }),
			item(3, { title: "Third" }),
		]);
		await page.goto("/");
		const list = page.getByRole("region", { name: "Articles" });
		await list.getByRole("link", { name: /Second/ }).click();
		const bar = toolbar(page);
		const heading = reader(page).getByRole("heading", { level: 2 });
		await expect(heading).toHaveText("Second");
		await bar.getByRole("button", { name: "Next article" }).click();
		await expect(heading).toHaveText("Third");
		await expect(page).toHaveURL(/\/item\/3$/);
		await expect(
			bar.getByRole("button", { name: "Next article" }),
		).toBeDisabled();
		await bar.getByRole("button", { name: "Previous article" }).click();
		await bar.getByRole("button", { name: "Previous article" }).click();
		await expect(heading).toHaveText("First");
		await expect(
			bar.getByRole("button", { name: "Previous article" }),
		).toBeDisabled();
		// Each opened article is marked read (the stub keeps no state, so the
		// second article is marked again when it opens again).
		await expect
			.poll(() => [
				...new Set(changes.map((change) => (change as [number])[0])),
			])
			.toEqual([2, 3, 1]);

		await reader(page)
			.getByRole("button", { name: "Back to the list" })
			.click();
		await expect(page).toHaveURL(/\/$/);
		await expect(list.getByRole("link", { name: /First/ })).toBeVisible();
		// The articles replaced each other, so Back leaves the app's history.
		await page.goForward();
		await expect(heading).toHaveText("First");
	});

	test("the title shows in the top bar once it scrolls away, and pressing it scrolls back up", async ({
		page,
	}) => {
		await serveItems(page, [
			item(1, { title: "A long title", text: TEXT.repeat(8) }),
		]);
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
		await page.goto("/item/1");
		const heading = reader(page).getByRole("heading", { level: 2 });
		await expect(heading).toHaveText("A long title");
		const bar = reader(page).getByRole("toolbar", { name: "Article options" });
		const toTop = bar.getByRole("button", {
			name: "A long title, back to the top",
		});
		// The opacity is on the whole of "12 left", around its visible text.
		const left = bar.getByText(/^\d+ left$/).locator("..");
		// Out of reach while the article's own title shows.
		await expect(toTop).toBeHidden();
		await expect(left).toHaveCSS("opacity", "1");

		// Once its text shows: there is nothing to scroll before.
		await expect
			.poll(() => reader(page).evaluate((e) => e.scrollHeight - e.clientHeight))
			.toBeGreaterThan(400);
		await reader(page).evaluate((pane) => pane.scrollTo(0, 400));
		await expect(toTop).toBeVisible();
		await expect(toTop).toHaveCSS("opacity", "1");
		await expect(left).toHaveCSS("opacity", "0");
		await expectAccessibleInBothSchemes(page);

		await toTop.click();
		await expect
			.poll(() => reader(page).evaluate((pane) => pane.scrollTop))
			.toBe(0);
		await expect(toTop).toBeHidden();
		await expect(left).toHaveCSS("opacity", "1");
	});

	test("the bars are one height, and their buttons line up with the list's", async ({
		page,
	}) => {
		await serveItems(page, [item(1), item(2, { title: "Second" })]);
		await page.goto("/");
		const box = async (locator: Locator) => {
			const found = await locator.boundingBox();
			if (!found) throw new Error("not laid out");
			return found;
		};
		const header = page.getByRole("region", { name: "Articles" });
		const sidebar = await box(
			header.getByRole("button", { name: "Show sidebar" }),
		);
		const listMore = await box(
			header.getByRole("button", { name: "List actions" }),
		);
		await header.getByRole("link", { name: /Second/ }).click();
		const top = reader(page).getByRole("toolbar", { name: "Article options" });
		const bottom = toolbar(page);
		await expect(top).toBeVisible();
		const back = await box(
			top.getByRole("button", { name: "Back to the list" }),
		);
		const more = await box(top.getByRole("button", { name: "More actions" }));
		const previous = await box(
			bottom.getByRole("button", { name: "Previous article" }),
		);
		const next = await box(
			bottom.getByRole("button", { name: "Next article" }),
		);
		// Back takes the sidebar button's place, ⋯ the list's ⋯.
		expect(back.x).toBe(sidebar.x);
		expect(more.x + more.width).toBe(listMore.x + listMore.width);
		// Previous sits under Back and Next under ⋯, 8 px from the edges.
		expect(back.x).toBe(8);
		expect(previous.x).toBe(back.x);
		expect(next.x + next.width).toBe(more.x + more.width);
		expect((await box(top)).height).toBe(52);
		expect((await box(bottom)).height).toBe(52);
		// The 8 buttons of 44 px still fit a 360 px screen, 4 px from its edges.
		await page.setViewportSize({ width: 360, height: 740 });
		await expect
			.poll(async () => {
				const last = await box(
					bottom.getByRole("button", { name: "Next article" }),
				);
				return last.x + last.width;
			})
			.toBe(356);
	});

	test("Next and Previous keep the focus and announce the title", async ({
		page,
	}) => {
		await serveItems(page, [
			item(1, { title: "First" }),
			item(2, { title: "Second" }),
			item(3, { title: "Third" }),
		]);
		await page.goto("/");
		await page
			.getByRole("region", { name: "Articles" })
			.getByRole("link", { name: /Second/ })
			.click();
		const bar = toolbar(page);
		await bar.getByRole("button", { name: "Next article" }).click();
		await expect(reader(page).getByRole("status")).toHaveText("Third");
		// Next is disabled at the end of the list: Previous takes the focus.
		await expect(
			bar.getByRole("button", { name: "Previous article" }),
		).toBeFocused();
		await bar.getByRole("button", { name: "Previous article" }).click();
		await expect(reader(page).getByRole("status")).toHaveText("Second");
		await expect(
			bar.getByRole("button", { name: "Previous article" }),
		).toBeFocused();
		expect(
			await new AxeBuilder({ page }).withTags(WCAG_TAGS).analyze(),
		).toHaveProperty("violations", []);
	});

	test.describe("changing article by gesture", () => {
		const LONG = { text: TEXT.repeat(8), expected_seconds: 900 };

		/** Opens `url`, then `open()` when given, and waits for the article
		    and for the gestures' code, which loads with the bottom bar. */
		async function openArticle(
			page: Page,
			url: string,
			title: string,
			open?: () => Promise<void>,
		) {
			const pullLoaded = page.waitForResponse((response) =>
				/\/pull-[^/]*\.js$/.test(response.url()),
			);
			await page.goto(url);
			await open?.();
			const heading = reader(page).getByRole("heading", { level: 2 });
			await expect(heading).toHaveText(title);
			// The text too, which sets where the article ends, in its font: a
			// font that loads late moves the end, and a pull counts only at it.
			await expect(reader(page)).toContainText("Ce qui change");
			await page.evaluate(() => document.fonts.ready);
			// Its images too: they load lazily, and one that arrives with another
			// shape than it declares moves the end as well.
			await reader(page).evaluate((pane) =>
				Promise.all(
					[...pane.querySelectorAll("img")].map((image) => {
						image.loading = "eager";
						return image.decode();
					}),
				),
			);
			await pullLoaded;
			return heading;
		}

		async function openSecond(page: Page) {
			await serveItems(page, [
				item(1, { title: "First", ...LONG }),
				item(2, { title: "Second", ...LONG }),
				item(3, { title: "Third", ...LONG }),
			]);
			return openArticle(page, "/", "Second", () =>
				page
					.getByRole("region", { name: "Articles" })
					.getByRole("link", { name: /Second/ })
					.click(),
			);
		}

		const toEnd = (page: Page) =>
			reader(page).evaluate((pane) => pane.scrollTo(0, pane.scrollHeight));

		// A pull counts once the article has stayed at its edge for 0.3 s
		// (pull.ts SETTLE), as a reader who stops at the end before pulling.
		// The 0.4 s count from the next frame, by when the browser has sent the
		// scroll events still pending: on a busy machine one can come late, and
		// its time stamp is when the article last moved.
		const pause = (page: Page) =>
			page.evaluate(
				() =>
					new Promise((resolve) =>
						requestAnimationFrame(() =>
							requestAnimationFrame(() => setTimeout(resolve, 400)),
						),
					),
			);

		test("past the end opens the next article at its top", async ({ page }) => {
			const heading = await openSecond(page);
			await toEnd(page);
			await pause(page);
			await drag(page, reader(page), 0, -250);
			await expect(heading).toHaveText("Third");
			await expect(page).toHaveURL(/\/item\/3$/);
			expect(await reader(page).evaluate((pane) => pane.scrollTop)).toBe(0);
			await expect(reader(page).getByRole("status")).toHaveText("Third");
		});

		test("the installed app never takes the pull at the top as a reload", async ({
			page,
		}) => {
			// The reader fills the screen, so Chrome treats it as the page's own
			// scroller and reads overscroll-behavior from the document: without
			// it, pull-to-refresh takes the gesture and cancels the pull.
			const behavior = () =>
				page.evaluate(
					() => getComputedStyle(document.documentElement).overscrollBehaviorY,
				);
			await serveItems(page, [item(1, { title: "First" })]);
			await page.goto("/");
			expect(await behavior()).toBe("auto");
			await page
				.getByRole("region", { name: "Articles" })
				.getByRole("link", { name: /First/ })
				.click();
			await expect(
				reader(page).getByRole("heading", { level: 2 }),
			).toBeVisible();
			expect(await behavior()).toBe("contain");
		});

		test("past the top opens the previous article", async ({ page }) => {
			const heading = await openSecond(page);
			await pause(page);
			await drag(page, reader(page), 0, 250);
			await expect(heading).toHaveText("First");
		});

		test("a short pull or a fling into the end doesn't", async ({ page }) => {
			const heading = await openSecond(page);
			await toEnd(page);
			await pause(page);
			// Short of the 100 px a pull takes.
			await drag(page, reader(page), 0, -60);
			// Scrolled up a little: the fling below runs into the end.
			await reader(page).evaluate((pane) => pane.scrollBy(0, -200));
			await drag(page, reader(page), 0, -500);
			expect(
				await reader(page).evaluate(
					(pane) => pane.scrollTop + pane.clientHeight >= pane.scrollHeight - 1,
				),
			).toBe(true);
			await page.waitForTimeout(300);
			await expect(heading).toHaveText("Second");
		});

		test("a swipe right after reaching the end scrolls on, not to the next", async ({
			page,
		}) => {
			const heading = await openSecond(page);
			// As a reader whose swipe reached the end, swiping on at once.
			await toEnd(page);
			await drag(page, reader(page), 0, -250);
			await page.waitForTimeout(300);
			await expect(heading).toHaveText("Second");
			// Stopped at the end for a moment, the same pull opens it.
			await pause(page);
			await drag(page, reader(page), 0, -250);
			await expect(heading).toHaveText("Third");
		});

		test("the label says when there is no next article", async ({ page }) => {
			await serveItems(page, [item(1, { title: "Only", ...LONG })]);
			await openArticle(page, "/item/1", "Only");
			await toEnd(page);
			await pause(page);
			const touch = await page.context().newCDPSession(page);
			const box = await reader(page).boundingBox();
			const x = (box?.width ?? 0) / 2;
			const y = (box?.y ?? 0) + (box?.height ?? 0) / 2;
			await touch.send("Input.dispatchTouchEvent", {
				type: "touchStart",
				touchPoints: [{ x, y }],
			});
			const move = (dy: number) =>
				touch.send("Input.dispatchTouchEvent", {
					type: "touchMove",
					touchPoints: [{ x, y: y - dy }],
				});
			for (let step = 1; step <= 10; step++) await move(step * 15);
			await expect(page.getByText("No next article")).toBeVisible();
			await touch.send("Input.dispatchTouchEvent", {
				type: "touchEnd",
				touchPoints: [],
			});
			await expect(page.getByText("No next article")).toBeHidden();
			await expect(page).toHaveURL(/\/item\/1$/);
		});

		test("a tap on an image opens it at once", async ({ page }) => {
			// Time is paused once the article shows: a viewer that waited for a
			// second tap would never open.
			await page.clock.install();
			const heading = await openSecond(page);
			const image = reader(page)
				.getByRole("button", { name: "Un graphique" })
				.nth(3);
			await image.evaluate((button) =>
				button.scrollIntoView({ block: "center" }),
			);
			await page.clock.pauseAt(await page.evaluate(() => Date.now() + 1000));
			await image.tap();
			await page.clock.runFor(100);
			await expect(
				page.getByRole("dialog", { name: "Un graphique" }),
			).toBeVisible();
			await expect(heading).toHaveText("Second");
		});

		test("a double-tap on the text changes nothing, and the browser may zoom", async ({
			page,
		}) => {
			const heading = await openSecond(page);
			const paragraph = reader(page)
				.getByText("Le noyau consomme moins")
				.nth(7);
			await paragraph.evaluate((p) => p.scrollIntoView({ block: "center" }));
			await doubleTap(page, paragraph, { x: 0.75, y: 0.5 });
			await page.waitForTimeout(400);
			await expect(heading).toHaveText("Second");
			expect(
				await reader(page)
					.locator("article")
					.evaluate((article) => getComputedStyle(article).touchAction),
			).toBe("auto");
		});
	});

	test("Back from an article opened by its link shows the list", async ({
		page,
	}) => {
		await serveItems(page, [item(1, { read: true })]);
		await page.goto("/item/1");
		await reader(page)
			.getByRole("button", { name: "Back to the list" })
			.click();
		await expect(page).toHaveURL(/\/$/);
		await expect(
			page.getByRole("region", { name: "Articles" }).getByRole("link"),
		).toBeVisible();
	});

	test("the bottom bar hides while reading on and comes back", async ({
		page,
	}) => {
		await serveItems(page, [
			item(1, { read: true, text: TEXT.repeat(8), expected_seconds: 900 }),
		]);
		await page.goto("/item/1");
		const star = toolbar(page).getByRole("button", { name: "Star" });
		await expect(star).toBeInViewport();
		const pane = reader(page);
		// Once its text shows: there is nothing to scroll before.
		await expect
			.poll(() => pane.evaluate((e) => e.scrollHeight - e.clientHeight))
			.toBeGreaterThan(800);
		await pane.evaluate((element) => element.scrollBy(0, 400));
		await expect(star).not.toBeInViewport();
		// Out of reach of the keyboard and screen readers while hidden.
		await expect(
			page.locator("[inert]").getByRole("button", { name: "Star" }),
		).toHaveCount(1);
		await pane.evaluate((element) => element.scrollBy(0, -200));
		await expect(star).toBeInViewport();
		await expect(page.locator("[inert]")).toHaveCount(0);
		await pane.evaluate((element) => element.scrollTo(0, element.scrollHeight));
		await expect(star).toBeInViewport();
	});
	test("Next loads more of the list near its end", async ({ page }) => {
		await serveItems(page, [
			item(1, { title: "First" }),
			item(2, { title: "Second" }),
			item(3, { title: "Third" }),
		]);
		await page.route(
			(url) => url.pathname === "/api/items",
			(route) => {
				const cursor = new URL(route.request().url()).searchParams.get(
					"cursor",
				);
				const [first, second, third] = [1, 2, 3].map((id) =>
					row(item(id, { title: ["First", "Second", "Third"][id - 1] })),
				);
				return route.fulfill({
					json: cursor
						? { items: [third], next_cursor: null, newest: "newest-1" }
						: { items: [first, second], next_cursor: "c2", newest: "newest-1" },
				});
			},
		);
		await page.goto("/item/2");
		const next = toolbar(page).getByRole("button", { name: "Next article" });
		await expect(next).toBeEnabled();
		await next.click();
		await expect(reader(page).getByRole("heading", { level: 2 })).toHaveText(
			"Third",
		);
	});

	test("a toast shows above the bottom bar", async ({ page }) => {
		await serveItems(page, [item(1, { read: true })], [1]);
		await page.goto("/item/1");
		const bar = toolbar(page);
		await bar.getByRole("button", { name: "Star" }).click();
		const toast = page.getByRole("alertdialog");
		await expect(toast).toBeVisible();
		const [toastBox, barBox] = await Promise.all([
			toast.boundingBox(),
			bar.boundingBox(),
		]);
		expect((toastBox?.y ?? 0) + (toastBox?.height ?? 0)).toBeLessThanOrEqual(
			barBox?.y ?? 0,
		);
	});
});

test("Focus hides the sidebar and the list, and stays on", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, "the phone shows one pane at a time");
	await page.setViewportSize({ width: 1280, height: 800 });
	await serveItems(page, [item(1), item(2)]);
	await page.goto("/item/1");
	const list = page.getByRole("region", { name: "Articles" });
	const nav = page.getByRole("navigation", { name: "Sources and views" });
	const focus = toolbar(page).getByRole("button", { name: "Focus" });
	await expect(list).toBeVisible();
	const narrow = (await reader(page).boundingBox())?.width ?? 0;

	// From a list row, focus moves to the button that brings the list back.
	await list.getByRole("link").first().focus();
	await page.keyboard.press("f");
	await expect(list).toBeHidden();
	await expect(nav).toBeHidden();
	const leave = toolbar(page).getByRole("button", { name: "Leave focus" });
	await expect(leave).toBeFocused();
	await expect
		.poll(async () => (await reader(page).boundingBox())?.width)
		.toBe(1280);
	expect(narrow).toBeLessThan(1280 * 0.7);

	// Previous/Next keep working, and it stays on after a reload.
	await toolbar(page).getByRole("button", { name: "Next article" }).click();
	await expect(page).toHaveURL("/item/2");
	await page.reload();
	await expect(leave).toBeVisible();
	await expect(list).toBeHidden();

	// Escape, the button or f bring the panes back.
	await reader(page).click({ position: { x: 600, y: 400 } });
	await page.keyboard.press("Escape");
	await expect(list).toBeVisible();
	await expect(nav).toBeVisible();
	await focus.click();
	await expect(list).toBeHidden();
	await page.keyboard.press("f");
	await expect(list).toBeVisible();

	// Without an open article, the list always shows.
	await focus.click();
	await page.goto("/");
	await expect(list).toBeVisible();
});

test("Back comes first beside the list too, and the article slides out before it goes", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, "the phone shows one pane at a time");
	await page.setViewportSize({ width: 1600, height: 800 });
	const items = Array.from({ length: 5 }, (_, i) =>
		item(i + 1, { title: `Article ${i + 1}` }),
	);
	await serveItems(page, items);
	await page.goto("/");
	const list = page.getByRole("region", { name: "Articles" });
	await list.getByRole("link", { name: /Article 2 / }).click();
	await expect(page).toHaveURL("/item/2");
	// One way out at every width: Back, as the browser's.
	const close = toolbar(page).getByRole("button", {
		name: "Back to the list",
	});
	await expect(toolbar(page).getByRole("button").first()).toHaveAccessibleName(
		"Back to the list",
	);
	await expect(
		toolbar(page).getByRole("button", { name: /^Close/ }),
	).toHaveCount(0);
	await expect(list).toBeVisible();
	await expectAccessibleInBothSchemes(page);

	// While the columns slide back, the reader keeps the article, out of
	// reach, at the width it had open.
	const closing = await close.evaluate(async (button: HTMLElement) => {
		const pane = button.closest("[data-pane=reader]") as HTMLElement;
		const frame = pane.children[1] as HTMLElement;
		const panes = pane.parentElement as HTMLElement;
		const width = frame.clientWidth;
		// Read as the phase changes, however slow the machine: the slide is
		// short.
		return new Promise((done) => {
			const observer = new MutationObserver(() => {
				observer.disconnect();
				done({
					phase: panes.getAttribute("data-reader"),
					title: !!frame.querySelector("h2"),
					inert: frame.inert,
					keepsWidth: Math.abs(frame.clientWidth - width) <= 16,
				});
			});
			observer.observe(panes, { attributeFilter: ["data-reader"] });
			button.click();
		});
	});
	expect(closing).toEqual({
		phase: "closing",
		title: true,
		inert: true,
		keepsWidth: true,
	});
	await expect(page).toHaveURL("/");
	await expect(reader(page)).toBeHidden();
	await expect(page.locator("[data-reader]")).toHaveAttribute(
		"data-reader",
		"closed",
	);
	await expect(list.getByRole("link", { name: /Article 2 / })).toBeFocused();

	// Another article in an open reader changes nothing in the layout;
	// Escape closes as Back does.
	await list.getByRole("link", { name: /Article 3 / }).click();
	await expect(page.locator("[data-reader]")).toHaveAttribute(
		"data-reader",
		"open",
	);
	await expect(reader(page).getByRole("heading", { level: 2 })).toHaveText(
		"Article 3",
	);
	await toolbar(page).getByRole("button", { name: "Next article" }).click();
	await expect(page).toHaveURL("/item/4");
	await expect(page.locator("[data-reader]")).toHaveAttribute(
		"data-reader",
		"open",
	);
	await reader(page).getByRole("heading", { level: 2 }).click();
	await page.keyboard.press("Escape");
	await expect(page).toHaveURL("/");
	await expect(list.getByRole("link", { name: /Article 4 / })).toBeFocused();
});

test("without room for both, the article takes the list's place, with Back", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, "the phone shows one pane at a time");
	// Under 1200 px the sidebar is a drawer: 1,000 px can't hold the list's
	// 380 px and a 40rem reader.
	await page.setViewportSize({ width: 1000, height: 800 });
	const items = Array.from({ length: 40 }, (_, i) =>
		item(i + 1, { title: `Article ${i + 1}` }),
	);
	await serveItems(page, items);
	await page.goto("/");
	const list = page.getByRole("region", { name: "Articles" });
	await expect(list.getByRole("link")).toHaveCount(40);
	await expect(reader(page)).toBeHidden();

	await list.evaluate((pane) => {
		pane.scrollTop = 600;
	});
	await list.getByRole("link", { name: /Article 20 / }).click();
	await expect(page).toHaveURL("/item/20");
	await expect(list).toBeHidden();
	const back = toolbar(page).getByRole("button", { name: "Back to the list" });
	await expect(toolbar(page).getByRole("button").first()).toHaveAccessibleName(
		"Back to the list",
	);
	await expectAccessibleInBothSchemes(page);

	// Next replaces the article; Escape returns to the list where it was.
	await toolbar(page).getByRole("button", { name: "Next article" }).click();
	await expect(page).toHaveURL("/item/21");
	await reader(page).getByRole("heading", { level: 2 }).click();
	await page.keyboard.press("Escape");
	await expect(page).toHaveURL("/");
	await expect(reader(page)).toBeHidden();
	await expect(list).toBeVisible();
	expect(await list.evaluate((pane) => pane.scrollTop)).toBe(600);
	await expect(list.getByRole("link", { name: /Article 21 / })).toBeFocused();

	await list.getByRole("link", { name: /Article 20 / }).click();
	await back.click();
	await expect(page).toHaveURL("/");
	await expect(list).toBeVisible();
});

test("hiding the sidebar can make room for the list and the reader side by side", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, "the phone shows one pane at a time");
	// 1,250 px less the 240 px sidebar leaves 1,010 px, short of 1,020.
	await page.setViewportSize({ width: 1250, height: 800 });
	await serveItems(page, [item(1, { title: "Article 1" })]);
	await page.goto("/item/1");
	const list = page.getByRole("region", { name: "Articles" });
	await expect(reader(page)).toBeVisible();
	await expect(list).toBeHidden();
	const back = toolbar(page).getByRole("button", { name: "Back to the list" });
	await expect(back).toBeVisible();
	await page.keyboard.press("b");
	await expect(list).toBeVisible();
	await expect(back).toBeVisible();
	await page.keyboard.press("b");
	await expect(list).toBeHidden();
	await back.click();
	await expect(page).toHaveURL("/");
	await expect(list).toBeVisible();
});

test("a device that chose Single pane reads with Focus instead", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, "Focus is for a wide screen");
	await page.setViewportSize({ width: 1600, height: 800 });
	await page.addInitScript(() => {
		if (!sessionStorage.getItem("seeded")) {
			sessionStorage.setItem("seeded", "1");
			localStorage.setItem("feedora.listLayout", "1");
		}
	});
	await serveItems(page, [item(1, { title: "Article 1" })]);
	await page.goto("/item/1");
	await expect(page.getByRole("region", { name: "Articles" })).toBeHidden();
	await expect(
		page.getByRole("navigation", { name: "Sources and views" }),
	).toBeHidden();
	expect(
		await page.evaluate(() => [
			localStorage.getItem("feedora.listLayout"),
			localStorage.getItem("feedora.focus"),
		]),
	).toEqual([null, "1"]);
});

test("Back to the list puts the focus on the row just read, which stays marked", async ({
	page,
	isMobile,
}) => {
	const items = Array.from({ length: 40 }, (_, i) =>
		item(i + 1, { title: `Article ${i + 1}` }),
	);
	await serveItems(page, items);
	await page.goto("/");
	const list = page.getByRole("region", { name: "Articles" });
	await expect(list.getByRole("link")).toHaveCount(40);
	await list.evaluate((pane) => {
		pane.scrollTop = 600;
	});
	const row = list.getByRole("link", { name: /Article 20 / });
	await row.click();
	await expect(page).toHaveURL("/item/20");
	// Beside the reader, the row clicked may have scrolled into view.
	const scrolled = isMobile
		? 600
		: await list.evaluate((pane) => pane.scrollTop);
	// On the reader's Back button (the phone), or Escape beside the list.
	if (isMobile) {
		await page.getByRole("button", { name: "Back to the list" }).click();
	} else {
		await reader(page).getByRole("heading", { level: 2 }).click();
		await page.keyboard.press("Escape");
	}
	await expect(page).toHaveURL("/");
	await expect(row).toBeFocused();
	await expect(row.locator("xpath=..")).toHaveAttribute("data-last", "true");
	// Within a pixel: beside the reader, the list widens again as it closes.
	expect(
		Math.abs((await list.evaluate((pane) => pane.scrollTop)) - scrolled),
	).toBeLessThanOrEqual(1);
	// Enter opens it again from there.
	await page.keyboard.press("Enter");
	await expect(page).toHaveURL("/item/20");
});

test("Side by side shows the list alone until an article opens beside it", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, "the phone shows one pane at a time");
	await page.setViewportSize({ width: 1600, height: 800 });
	const items = Array.from({ length: 40 }, (_, i) =>
		item(i + 1, { title: `Article ${i + 1}` }),
	);
	await serveItems(page, items);
	await page.goto("/");
	const list = page.getByRole("region", { name: "Articles" });
	const width = async () => (await list.boundingBox())?.width ?? 0;
	await expect(list.getByRole("link")).toHaveCount(40);
	// No empty reader pane while nothing is open: the list takes the width.
	await expect(reader(page)).toBeHidden();
	await expect(page.getByText(/Select an article/)).toHaveCount(0);
	await expect.poll(width).toBeGreaterThan(1300);

	const row = list.getByRole("link", { name: /Article 30 / });
	const start = (await row.boundingBox())?.x;
	await row.click();
	await expect(page).toHaveURL("/item/30");
	await expect(reader(page)).toBeVisible();
	await expect.poll(width).toBeLessThan(500);
	// Only the rows' end moves as the list narrows.
	expect((await row.boundingBox())?.x).toBe(start);
	// The row opened stays in view as the list narrows.
	await expect(row).toBeInViewport();

	await reader(page).getByRole("heading", { level: 2 }).click();
	await page.keyboard.press("Escape");
	await expect(reader(page)).toBeHidden();
	await expect.poll(width).toBeGreaterThan(1300);
	await expect(row).toBeFocused();
});

test("Previous and Next work on an article opened by its URL", async ({
	page,
	isMobile,
}) => {
	// The article is read, so the Unread list doesn't hold it.
	const items = [
		item(1, { title: "First" }),
		item(2, { title: "Second", read: true }),
		item(3, { title: "Third" }),
	];
	await serveItems(page, items);
	await page.route(
		(url) => url.pathname === "/api/items",
		(route) =>
			route.fulfill({
				json: {
					items: items.filter((i) => !i.read).map(row),
					next_cursor: null,
					newest: "newest-1",
				},
			}),
	);
	const asked: string[] = [];
	await page.route(/\/api\/items\/2\/neighbors/, (route) => {
		asked.push(new URL(route.request().url()).search);
		return route.fulfill({
			json: {
				previous: { id: 1, title: "First" },
				next: { id: 3, title: "Third" },
			},
		});
	});
	await page.goto("/source/1/item/2");
	const heading = reader(page).getByRole("heading", { level: 2 });
	await expect(heading).toHaveText("Second");
	const next = page.getByRole("button", { name: "Next article" });
	await expect(
		page.getByRole("button", { name: "Previous article" }),
	).toBeEnabled();
	await next.click();
	await expect(heading).toHaveText("Third");
	await expect(page).toHaveURL(/\/source\/1\/item\/3$/);
	// The view of the URL, with its choices.
	expect(asked[0]).toMatch(/view=source&id=1&unread=true$/);
	if (isMobile) return;
	// k goes where Previous goes.
	await page.goto("/source/1/item/2");
	await expect(heading).toHaveText("Second");
	await expect(
		page.getByRole("button", { name: "Previous article" }),
	).toBeEnabled();
	await page.keyboard.press("k");
	await expect(heading).toHaveText("First");
});

test("text extracted after the article opened replaces the note on its own", async ({
	page,
}) => {
	await page.clock.install();
	// Read already: a poll due while Mark read is on its way shows the copy
	// it has, so its request would wait for the next poll.
	const pending = item(1, { text: null, content_from: null, read: true });
	const items = [pending];
	await serveItems(page, items);
	let asked = 0;
	page.on("request", (request) => {
		if (/\/api\/items\/1$/.test(request.url()) && request.method() === "GET")
			asked += 1;
	});
	await page.goto("/item/1");
	const article = reader(page);
	await expect(article).toContainText("Text not extracted yet");

	// Still pending: asked again, the note stays.
	await page.clock.runFor(5_000);
	await expect.poll(() => asked).toBe(2);
	await expect(article).toContainText("Text not extracted yet");

	// Extracted: the text replaces the note, and nothing more is asked.
	items[0] = item(1, { read: true });
	await page.clock.runFor(5_000);
	await expect(article.getByText("Text not extracted yet")).toHaveCount(0);
	await expect(article.getByRole("heading", { level: 2 })).toBeVisible();
	await expect(article).toContainText("Le noyau consomme moins");
	await page.clock.runFor(15_000);
	expect(asked).toBe(3);
});

test("an article gone while its text was awaited isn't asked again", async ({
	page,
}) => {
	await page.clock.install();
	const items = [item(1, { text: null, content_from: null, read: true })];
	await serveItems(page, items);
	let asked = 0;
	page.on("request", (request) => {
		if (/\/api\/items\/1$/.test(request.url()) && request.method() === "GET")
			asked += 1;
	});
	await page.goto("/item/1");
	await expect(reader(page)).toContainText("Text not extracted yet");

	// Merged into another article by its address: Not found from now on.
	items.length = 0;
	await page.clock.runFor(5_000);
	await expect.poll(() => asked).toBe(2);
	await page.clock.runFor(30_000);
	await page.evaluate(() => 0);
	expect(asked).toBe(2);
});

test("a star given while the waiting article is asked again stays", async ({
	page,
}) => {
	await page.clock.install();
	const pending = item(1, { text: null, content_from: null, read: true });
	await serveItems(page, [pending]);
	// The second load answers only after the star, with the state before it.
	let release = () => {};
	const held = new Promise<void>((resolve) => {
		release = resolve;
	});
	let loads = 0;
	await page.route(/\/api\/items\/1$/, async (route) => {
		if (route.request().method() !== "GET") return route.fallback();
		loads += 1;
		if (loads === 2) await held;
		return route.fulfill({ json: pending });
	});
	await page.goto("/item/1");
	await expect(reader(page)).toContainText("Text not extracted yet");
	await page.clock.runFor(5_000);
	await expect.poll(() => loads).toBe(2);

	const star = toolbar(page).getByRole("button", { name: "Star" });
	await star.click();
	await expect(star).toHaveAttribute("aria-pressed", "true");
	release();
	await page.evaluate(() => 0);
	await expect(star).toHaveAttribute("aria-pressed", "true");
});
