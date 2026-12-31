// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import type { Item, ItemRow, Source, StoryMember } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { serveStatus } from "./status";

const SOURCE: Source = {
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
};

// The open article's story: Hacker News, the most similar, then Ars
// Technica, already read.
const MEMBERS: StoryMember[] = [
	{
		id: 3,
		title: "Kernel 6.18 is out",
		first_seen_at: "2026-11-03T11:00:00Z",
		read: false,
		sources: [{ id: 3, title: "Hacker News: Best" }],
	},
	{
		id: 2,
		title: "Linux 6.18 cuts idle power use on laptops",
		first_seen_at: "2026-11-03T08:00:00Z",
		read: true,
		sources: [{ id: 2, title: "Ars Technica" }],
	},
];

function item(story: StoryMember[]): Item {
	return {
		id: 1,
		title: "Le noyau Linux 6.18 améliore la gestion de l'énergie",
		url: "https://feedora.example.com/1",
		author: null,
		published_at: "2026-11-03T09:30:00Z",
		first_seen_at: "2026-11-03T09:45:00Z",
		listed_at: "2026-11-03T09:30:00Z",
		sources: [
			{ id: 1, title: "Le Monde", comments_url: null, comments_site: null },
			{
				id: 4,
				title: "Lobsters, the computing-focused community",
				comments_url: null,
				comments_site: null,
			},
		],
		text: "Le noyau consomme moins d'énergie en veille.",
		content_from: "page",
		text_removed: false,
		page_blocked: null,
		has_feed_text: false,
		own_text: false,
		media: null,
		lang: "fr",
		expected_seconds: 10,
		read: true,
		starred: false,
		picked: false,
		feedback: null,
		summary: null,
		has_discussion: false,
		discussion_summary: null,
		translations: [],
		story,
		topics: [],
		highlights: [],
	};
}

const ROW: ItemRow = {
	id: 1,
	title: "Le noyau Linux 6.18 améliore la gestion de l'énergie",
	url: "https://feedora.example.com/1",
	sources: [
		{ id: 1, title: "Le Monde" },
		{ id: 4, title: "Lobsters, the computing-focused community" },
	],
	published_at: null,
	first_seen_at: new Date().toISOString(),
	listed_at: new Date().toISOString(),
	read: false,
	starred: false,
	picked: false,
	label: null,
	story_others: 2,
	picture: null,
};

/** Serves the story's second article; unlinking takes a member out of the
    story the article is served with. Returns the articles unlinked. */
async function serveStory(page: Page) {
	await serveStatus(
		page,
		{ time_zone: "Europe/Paris", topic_suggestions: 0 },
		[SOURCE],
		{
			items: [ROW],
			next_cursor: null,
			newest: "newest-1",
		},
	);
	const split: number[] = [];
	await page.route(/\/api\/items\/1$/, (route) => {
		const left = MEMBERS.filter((member) => !split.includes(member.id));
		return route.fulfill({ json: item(left) });
	});
	await page.route(/\/api\/items\/\d+\/not-same-story$/, (route) => {
		split.push(Number(/\/items\/(\d+)/.exec(route.request().url())?.[1]));
		return route.fulfill({ json: { read: false } });
	});
	return split;
}

test("a story's row counts what the reader names", async ({ page }) => {
	await serveStory(page);
	await page.goto("/");
	// Lobsters, and the story's 2 other articles.
	await expect(page.locator("li[data-id='1']")).toContainText(
		"Le Monde+3 more",
	);
});

test("the reader lists the story's other articles and unlinks them", async ({
	page,
}) => {
	const split = await serveStory(page);
	await page.goto("/item/1");
	const story = page.getByRole("region", { name: "Also covered by" });
	await expect(story).toBeVisible();
	// The article's own other feeds stay on its source line.
	const article = page.getByRole("region", { name: "Article", exact: true });
	await expect(article).toContainText(
		"Le Monde· also on Lobsters, the computing-focused community",
	);
	// The other articles only, the most similar first, each named with its
	// source for assistive tech, the source on hover for the eye.
	await expect(story.getByRole("listitem")).toHaveCount(2);
	await expect(story.getByRole("link")).toHaveText([
		"Kernel 6.18 is out",
		"Linux 6.18 cuts idle power use on laptops",
	]);
	await expect(
		story.getByRole("link", {
			name: "Hacker News: Best: Kernel 6.18 is out",
		}),
	).toHaveAttribute("href", "/item/3");
	await expect(story.getByTitle("Ars Technica")).toBeVisible();
	await expect(story.getByRole("button")).toHaveCount(2);
	const unlink = story.getByRole("button", {
		name: "Not the same story: Kernel 6.18 is out",
	});
	// Its tooltip, shown on keyboard focus, names the action without the title.
	await unlink.focus();
	await page.keyboard.press("Shift+Tab");
	await page.keyboard.press("Tab");
	await expect(page.getByRole("tooltip")).toHaveText("Not the same story");
	await story.scrollIntoViewIfNeeded();
	await expectAccessibleInBothSchemes(page, {
		include: '[aria-label="Article"]',
		screenshot: "story-reader",
	});

	await unlink.click();
	await expect(story.getByRole("listitem")).toHaveCount(1);
	expect(split).toEqual([3]);
	await expect(page.getByText("Moved to a story of its own.")).toBeVisible();
	await expect(
		story.getByRole("heading", { name: "Also covered by" }),
	).toBeFocused();
	// Unlinking the last one leaves this article alone: no story to show.
	await story
		.getByRole("button", {
			name: "Not the same story: Linux 6.18 cuts idle power use on laptops",
		})
		.click();
	await expect(story).toHaveCount(0);
	await expect(
		page.getByRole("heading", { level: 2, name: /^Le noyau Linux/ }),
	).toBeFocused();
});

test("the story comes before the summaries, which come last before the text", async ({
	page,
}) => {
	await serveStory(page);
	await page.goto("/item/1");
	const story = page.getByRole("region", { name: "Also covered by" });
	const summaries = page.getByRole("tablist", { name: "Summaries" });
	await expect(story).toBeVisible();
	await expect(summaries).toBeVisible();
	const storyBox = await story.boundingBox();
	const tabsBox = await summaries.boundingBox();
	expect(storyBox && tabsBox && storyBox.y < tabsBox.y).toBe(true);
});

test("a long story shows its first 3 articles, then Show N more", async ({
	page,
}) => {
	const many: StoryMember[] = Array.from({ length: 8 }, (_, i) => ({
		id: 10 + i,
		title: `Report ${i + 1}`,
		first_seen_at: "2026-11-03T08:00:00Z",
		read: false,
		sources: [{ id: 2, title: "Ars Technica" }],
	}));
	await serveStatus(
		page,
		{ time_zone: "Europe/Paris", topic_suggestions: 0 },
		[SOURCE],
		{
			items: [ROW],
			next_cursor: null,
			newest: "newest-1",
		},
	);
	await page.route(/\/api\/items\/1$/, (route) =>
		route.fulfill({ json: item(many) }),
	);
	await page.goto("/item/1");
	const story = page.getByRole("region", { name: "Also covered by" });
	await expect(story.getByRole("listitem")).toHaveCount(3);
	await story.getByRole("button", { name: "Show 5 more" }).click();
	await expect(story.getByRole("listitem")).toHaveCount(8);
	await expect(story.getByRole("button", { name: /^Show/ })).toHaveCount(0);
	// The first article it shows takes the focus.
	await expect(story.getByRole("link", { name: /Report 4$/ })).toBeFocused();
});
