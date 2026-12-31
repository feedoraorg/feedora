// SPDX-License-Identifier: AGPL-3.0-only

import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import type { Item, ItemRow, Source } from "../src/lib/apiTypes";
import { settled } from "./settled";
import { serveStatus } from "./status";

// The app targets WCAG 2.2 AA.
const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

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

function row({ id, title, url, read, starred }: Item): ItemRow {
	return {
		id,
		title,
		url,
		sources: [{ id: 1, title: "Le Monde" }],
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

/** Serves three articles, keeping their state, and records state changes. */
async function serveItems(page: Page) {
	const items = [item(1), item(2), item(3)];
	await serveStatus(
		page,
		{
			unread: {
				stream: 3,
				today: 0,
				sources: [{ id: 1, count: 3 }],
				saved: [],
				topics: [],
				categories: [],
				trends: [],
			},
		},
		SOURCES,
		{ items: items.map(row), next_cursor: null, newest: "newest-1" },
	);
	const changes: unknown[] = [];
	await page.route(/\/api\/items\/\d+(\/state)?$/, (route) => {
		const request = route.request();
		const id = Number(/\/items\/(\d+)/.exec(request.url())?.[1]);
		const found = items.find((i) => i.id === id);
		if (!found) return route.fulfill({ status: 404, json: {} });
		if (request.method() === "PUT") {
			const { read_via, ...change } = request.postDataJSON();
			changes.push([id, request.postDataJSON()]);
			Object.assign(found, change);
			if (change.feedback === -1) found.read = true;
			const { read, starred, feedback } = found;
			return route.fulfill({ json: { read, starred, feedback } });
		}
		return route.fulfill({ json: found });
	});
	return changes;
}

function list(page: Page) {
	return page.getByRole("region", { name: "Articles" });
}

function reader(page: Page) {
	return page.getByRole("region", { name: "Article", exact: true });
}

// The keys do the same on every screen, so they are checked with the
// desktop's layout; what a touch screen shows instead is checked on the phone.
const KEYS = "the keys are checked on the desktop";

async function expectOpen(page: Page, id: number) {
	await expect(page).toHaveURL(new RegExp(`/item/${id}$`));
	await expect(
		reader(page).getByRole("heading", { name: `Article ${id}` }),
	).toBeVisible();
}

test("j and k open the next and previous article, o and Enter the first", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, KEYS);
	await serveItems(page);
	await page.goto("/");
	await expect(list(page).getByRole("link")).toHaveCount(3);

	await page.keyboard.press("o");
	await expectOpen(page, 1);
	await page.keyboard.press("j");
	await expectOpen(page, 2);
	await page.keyboard.press("j");
	await expectOpen(page, 3);
	// At the end nothing changes.
	await page.keyboard.press("j");
	await expectOpen(page, 3);
	await page.keyboard.press("k");
	await expectOpen(page, 2);
	// Each article took the place of the one before: Back closes the reader,
	// and the focus is on the row just read, which Enter opens again.
	await page.goBack();
	await expect(page).toHaveURL(/\/$/);
	await expect(
		list(page).getByRole("link", { name: /Article 2/ }),
	).toBeFocused();
	await page.keyboard.press("Enter");
	await expectOpen(page, 2);

	// With no row focused, Enter opens the first.
	await page.goto("/");
	await expect(list(page).getByRole("link")).toHaveCount(3);
	await page.keyboard.press("Enter");
	await expectOpen(page, 1);
});

test("o opens the focused row, and j moves the focus with the article", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, KEYS);
	await serveItems(page);
	await page.goto("/");
	const second = list(page).getByRole("link", { name: /Article 2/ });
	await second.focus();
	await page.keyboard.press("o");
	await expectOpen(page, 2);
	await page.keyboard.press("j");
	await expectOpen(page, 3);
	await expect(
		list(page).getByRole("link", { name: /Article 3/ }),
	).toBeFocused();
});

test("the open article's keys star, like, dislike and toggle read", async ({
	page,
	context,
	isMobile,
}) => {
	test.skip(isMobile, KEYS);
	const changes = await serveItems(page);
	await page.goto("/item/1");
	await expectOpen(page, 1);
	await expect
		.poll(() => changes)
		.toEqual([[1, { read: true, read_via: "open" }]]);

	await page.keyboard.press("s");
	await page.keyboard.press("+");
	await page.keyboard.press("-");
	await page.keyboard.press("-");
	await page.keyboard.press("m");
	await expect
		.poll(() => changes.slice(1))
		.toEqual([
			[1, { starred: true }],
			[1, { feedback: 1 }],
			[1, { feedback: -1 }],
			[1, { feedback: null }],
			[1, { read: false }],
		]);
	await expect(
		reader(page).getByRole("button", { name: "Star" }),
	).toHaveAttribute("aria-pressed", "true");

	// v opens the original in a new tab.
	await context.route("https://feedora.example.com/1", (route) =>
		route.fulfill({ contentType: "text/html", body: "The original" }),
	);
	const popup = context.waitForEvent("page");
	await page.keyboard.press("v");
	expect((await popup).url()).toBe("https://feedora.example.com/1");
});

test("keys typed in a field or with Ctrl do nothing", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, KEYS);
	const changes = await serveItems(page);
	await page.goto("/item/1");
	await expectOpen(page, 1);
	await page.keyboard.press("Control+s");
	await page.keyboard.press("Alt+m");
	expect(changes).toEqual([[1, { read: true, read_via: "open" }]]);
});

test("? and the sidebar link open the shortcuts, ? closes them", async ({
	page,
	isMobile,
}) => {
	await serveItems(page);
	await page.goto("/");
	await expect(list(page).getByRole("link")).toHaveCount(3);
	await page.keyboard.press("?");
	const help = page.getByRole("dialog", { name: "Keyboard shortcuts" });
	await expect(help).toBeVisible();
	await expect(help.getByRole("heading", { level: 3 })).toHaveText([
		"Navigation",
		"Article",
		"AI and audio",
		"General",
	]);
	await expect(help).toContainText("Shift+SSummarize or regenerate");
	await expect(help).toContainText("o or EnterOpen article");
	await expect(help).toContainText("Shift+AMark all as read");
	await settled(page);
	const results = await new AxeBuilder({ page }).withTags(WCAG_TAGS).analyze();
	expect(results.violations).toEqual([]);
	await page.keyboard.press("?");
	await expect(help).toBeHidden();

	if (isMobile) {
		// A touch screen rarely has a keyboard: the link isn't shown.
		await page.getByRole("button", { name: "Show sidebar" }).click();
		const drawer = page.getByRole("dialog", { name: "Sources and views" });
		await expect(drawer.getByRole("link", { name: "Settings" })).toBeVisible();
		await expect(
			drawer.getByRole("button", { name: "Keyboard shortcuts" }),
		).toBeHidden();
		// Turned off with a keyboard, the link is the way to turn them on.
		await page.keyboard.press("Escape");
		await expect(drawer).toBeHidden();
		await page.keyboard.press("?");
		await help.getByText("Single-key shortcuts", { exact: true }).click();
		await page.keyboard.press("Escape");
		await expect(help).toBeHidden();
		await page.getByRole("button", { name: "Show sidebar" }).click();
		await drawer.getByRole("button", { name: "Keyboard shortcuts" }).click();
		await expect(help.getByRole("switch")).not.toBeChecked();
		return;
	}
	await page.getByRole("button", { name: "Keyboard shortcuts" }).click();
	await expect(help).toBeVisible();
	await help.getByRole("button", { name: "Close" }).click();
	await expect(help).toBeHidden();
});

test("the switch in the list turns single-key shortcuts off on this device", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, KEYS);
	await serveItems(page);
	await page.goto("/");
	await expect(list(page).getByRole("link")).toHaveCount(3);
	await page.keyboard.press("?");
	const help = page.getByRole("dialog", { name: "Keyboard shortcuts" });
	const single = help.getByRole("switch", { name: "Single-key shortcuts" });
	await expect(single).toBeChecked();
	await help.getByText("Single-key shortcuts", { exact: true }).click();
	await expect(single).not.toBeChecked();
	await settled(page);
	await page.screenshot({ path: test.info().outputPath("shortcuts-off.png") });
	// `?` closes the list no more; Escape does.
	await page.keyboard.press("?");
	await expect(help).toBeVisible();
	await page.keyboard.press("Escape");
	await expect(help).toBeHidden();

	await page.reload();
	await expect(list(page).getByRole("link")).toHaveCount(3);
	await page.keyboard.press("?");
	await page.keyboard.press("/");
	await expect(
		page.getByRole("searchbox", { name: "Search articles" }),
	).not.toBeFocused();
	await expect(help).toBeHidden();

	// The sidebar's link still opens the list, to turn them on again.
	await page.getByRole("button", { name: "Keyboard shortcuts" }).click();
	await help.getByText("Single-key shortcuts", { exact: true }).click();
	await page.keyboard.press("?");
	await expect(help).toBeHidden();
	await page.keyboard.press("?");
	await expect(help).toBeVisible();
});

test("/ puts the focus in the search box, also from the drawer", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, KEYS);
	await serveItems(page);
	await page.goto("/");
	await expect(list(page).getByRole("link")).toHaveCount(3);
	await page.keyboard.press("/");
	const search = page.getByRole("searchbox", { name: "Search articles" });
	await expect(search).toBeFocused();
	// The slash is a shortcut, not typed.
	await expect(search).toHaveValue("");
	// Below 1024 px the drawer opens first.
	await search.blur();
	await page.setViewportSize({ width: 900, height: 800 });
	await page.keyboard.press("/");
	await expect(
		page
			.getByRole("dialog", { name: "Sources and views" })
			.getByRole("searchbox"),
	).toBeFocused();
});

test("Shift+R refreshes all sources, Shift+A asks to mark all read", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, KEYS);
	await serveItems(page);
	let refreshes = 0;
	await page.route("/api/sources/refresh", (route) => {
		refreshes += 1;
		return route.fulfill({ status: 204 });
	});
	await page.goto("/");
	await expect(list(page).getByRole("link")).toHaveCount(3);
	await page.keyboard.press("Shift+R");
	await expect(page.getByRole("alertdialog")).toContainText(
		"Checking every source for new articles.",
	);
	expect(refreshes).toBe(1);

	await page.keyboard.press("Shift+A");
	const dialog = page.getByRole("alertdialog", { name: "Mark all as read?" });
	await expect(dialog).toContainText("3 unread articles in Stream");
	await dialog.getByRole("button", { name: "Cancel" }).click();
});
