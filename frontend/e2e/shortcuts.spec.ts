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
		sources: [{ id: 1, title: "Le Monde", comments_url: null }],
		text: `The text of article ${id}.`,
		content_from: "page",
		lang: "en",
		word_count: 5,
		read: false,
		starred: false,
		feedback: null,
	};
}

function row({ id, title, url, read, starred }: Item): ItemRow {
	return {
		id,
		title,
		url,
		sources: [{ id: 1, title: "Le Monde" }],
		first_seen_at: new Date().toISOString(),
		read,
		starred,
		label: null,
	};
}

/** Serves three articles, keeping their state, and records state changes. */
async function serveItems(page: Page) {
	const items = [item(1), item(2), item(3)];
	await serveStatus(
		page,
		{ unread: { stream: 3, sources: [{ id: 1, count: 3 }] } },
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
		"General",
	]);
	await expect(help).toContainText("bToggle sidebar");
	await expect(help).toContainText("EscClose drawer or dialog");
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
		return;
	}
	await page.getByRole("button", { name: "Keyboard shortcuts" }).click();
	await expect(help).toBeVisible();
	await help.getByRole("button", { name: "Close" }).click();
	await expect(help).toBeHidden();
});

test("/ puts the focus in the search box, also from the drawer", async ({
	page,
	isMobile,
}) => {
	await serveItems(page);
	await page.goto("/");
	await expect(list(page).getByRole("link")).toHaveCount(3);
	await page.keyboard.press("/");
	const search = page.getByRole("searchbox", { name: "Search articles" });
	await expect(search).toBeFocused();
	// The slash is a shortcut, not typed.
	await expect(search).toHaveValue("");
	if (!isMobile) {
		// Below 1200 px the drawer opens first.
		await search.blur();
		await page.setViewportSize({ width: 900, height: 800 });
		await page.keyboard.press("/");
		await expect(
			page
				.getByRole("dialog", { name: "Sources and views" })
				.getByRole("searchbox"),
		).toBeFocused();
	}
});
