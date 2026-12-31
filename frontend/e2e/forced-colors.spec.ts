// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import type { Item, ItemRow } from "../src/lib/apiTypes";
import { serveStatus } from "./status";

// Forced colors (Windows contrast themes) drop backgrounds and shadows: what
// they draw needs an outline, a border or a system color too.

test.skip(({ isMobile }) => isMobile, "a computer's contrast themes");

test.use({ contextOptions: { forcedColors: "active" } });

/** The focused element's outline: a transparent one shows too. */
function outline(page: Page) {
	return page.evaluate(() => {
		const style = getComputedStyle(document.activeElement ?? document.body);
		return `${style.outlineStyle} ${style.outlineWidth}`;
	});
}

test("the UI kit's tabs, choices and sliders show their focus and state", async ({
	page,
}) => {
	await page.goto("/ui-kit.html");
	const tab = page.getByRole("tab", { name: "Summary" });
	await page.getByRole("radio", { name: "Unread" }).focus();
	await page.keyboard.press("Tab");
	await expect(tab).toBeFocused();
	expect(await outline(page)).toBe("solid 2px");
	await page.keyboard.press("Tab");
	await expect(page.getByRole("tabpanel")).toBeFocused();
	expect(await outline(page)).toBe("solid 2px");

	// The browser draws the slider: its own colors are dropped.
	await page.keyboard.press("Tab");
	const slider = page.getByRole("slider", { name: "Position" });
	await expect(slider).toBeFocused();
	await expect(slider).toHaveCSS("appearance", "auto");

	// The chosen option is told by its fill, the focus by an outline alone.
	const choices = page.getByRole("radiogroup", { name: "Show" });
	const chosen = choices.getByRole("radio", { name: "Unread" });
	const other = choices.getByRole("radio", { name: "All" });
	const background = (option: typeof chosen) =>
		option.evaluate((element) => getComputedStyle(element).backgroundColor);
	expect(await background(chosen)).not.toBe(await background(other));
	await expect(chosen).not.toHaveCSS("outline-style", "solid");
});

const ITEM: Item = {
	id: 1,
	title: "A kernel release",
	url: "https://feedora.example.com/1",
	author: null,
	published_at: "2026-11-24T06:00:00Z",
	first_seen_at: "2026-11-24T06:10:00Z",
	listed_at: "2026-11-24T06:00:00Z",
	sources: [{ id: 1, title: "LWN", comments_url: null, comments_site: null }],
	text: "[▶ Video](https://www.youtube.com/watch?v=abc12345678)\n\n[▶ Video](https://video.example.com/1)",
	content_from: "page",
	text_removed: false,
	page_blocked: null,
	has_feed_text: false,
	own_text: false,
	media: {
		url: "https://cdn.example.com/episode.mp3",
		type: "audio/mpeg",
		seconds: 60,
	},
	lang: "en",
	expected_seconds: 5,
	read: false,
	starred: false,
	picked: false,
	feedback: null,
	summary: null,
	has_discussion: false,
	discussion_summary: null,
	translations: [],
	story: [
		{
			id: 2,
			title: "The kernel is out",
			first_seen_at: "2026-11-03T11:00:00Z",
			read: false,
			sources: [{ id: 2, title: "Ars Technica" }],
		},
	],
	topics: [],
	highlights: [],
};

const ROW: ItemRow = {
	id: 1,
	title: ITEM.title,
	url: ITEM.url,
	sources: [{ id: 1, title: "LWN" }],
	published_at: null,
	first_seen_at: ITEM.first_seen_at,
	listed_at: ITEM.listed_at,
	read: false,
	starred: false,
	picked: false,
	label: null,
	story_others: 1,
	picture: null,
};

test("a story's and a media card's links show the focus, and the unread dot shows", async ({
	page,
}) => {
	await serveStatus(page, {}, [], {
		items: [ROW],
		next_cursor: null,
		newest: "newest-1",
	});
	await page.route("/api/items/1", (route) => route.fulfill({ json: ITEM }));
	await page.goto("/today");
	const dot = page.getByRole("img", { name: "Unread" }).first();
	await expect(dot).toBeVisible();
	const [fill, behind] = await dot.evaluate((element) => [
		getComputedStyle(element).backgroundColor,
		getComputedStyle(document.body).backgroundColor,
	]);
	expect(fill).not.toBe(behind);

	await page.goto("/item/1");
	const reader = page.getByRole("region", { name: "Article", exact: true });
	const links = [
		reader.getByRole("link", { name: /The kernel is out/ }),
		reader.getByRole("link", { name: "Open file" }),
		reader.getByRole("link", { name: "Open video" }),
		reader.getByRole("link", { name: /video\.example\.com/ }),
	];
	for (const link of links) {
		await expect(link).toBeVisible();
		// A key first: the focus shows as the keyboard's.
		await page.keyboard.press("Shift");
		await link.focus();
		expect(await outline(page)).toBe("solid 2px");
	}
});
