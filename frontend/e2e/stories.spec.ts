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
	icon_url: null,
};

// The open article, also on Lobsters, joined Ars Technica's story, then
// Hacker News joined it.
const MEMBERS: StoryMember[] = [
	{
		id: 2,
		title: "Linux 6.18 cuts idle power use on laptops",
		first_seen_at: "2026-11-03T08:00:00Z",
		read: true,
		current: false,
		sources: [{ id: 2, title: "Ars Technica" }],
	},
	{
		id: 1,
		title: "Le noyau Linux 6.18 améliore la gestion de l'énergie",
		first_seen_at: "2026-11-03T09:45:00Z",
		read: true,
		current: true,
		sources: [
			{ id: 1, title: "Le Monde" },
			{ id: 4, title: "Lobsters, the computing-focused community" },
		],
	},
	{
		id: 3,
		title: "Kernel 6.18 is out",
		first_seen_at: "2026-11-03T11:00:00Z",
		read: false,
		current: false,
		sources: [{ id: 3, title: "Hacker News: Best" }],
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
		lang: "fr",
		expected_seconds: 10,
		read: true,
		starred: false,
		feedback: null,
		summary: null,
		has_discussion: false,
		discussion_summary: null,
		story,
		topics: [],
	};
}

const ROW: ItemRow = {
	id: 1,
	title: "Le noyau Linux 6.18 améliore la gestion de l'énergie",
	url: "https://feedora.example.com/1",
	sources: [{ id: 1, title: "Le Monde" }],
	published_at: null,
	first_seen_at: new Date().toISOString(),
	read: false,
	starred: false,
	label: null,
	more_sources: 2,
};

/** Serves the story's second article; unlinking takes a member out of the
    story the article is served with. Returns the articles unlinked. */
async function serveStory(page: Page) {
	await serveStatus(page, { time_zone: "Europe/Paris" }, [SOURCE], {
		items: [ROW],
		next_cursor: null,
		newest: "newest-1",
	});
	const split: number[] = [];
	await page.route(/\/api\/items\/1$/, (route) => {
		const left = MEMBERS.filter((member) => !split.includes(member.id));
		// Alone in its story, an article has none to show.
		return route.fulfill({ json: item(left.length > 1 ? left : []) });
	});
	await page.route(/\/api\/items\/\d+\/not-same-story$/, (route) => {
		split.push(Number(/\/items\/(\d+)/.exec(route.request().url())?.[1]));
		return route.fulfill({ json: { read: false } });
	});
	return split;
}

test("a story's row counts its other sources", async ({ page }) => {
	await serveStory(page);
	await page.goto("/");
	await expect(page.locator("li[data-id='1']")).toContainText(
		"Le Monde+2 sources",
	);
});

test("the reader shows the story as a tree and unlinks its articles", async ({
	page,
}) => {
	const split = await serveStory(page);
	await page.goto("/item/1");
	const story = page.getByRole("region", { name: /^Covered by/ });
	await expect(
		story.getByRole("heading", { name: "Covered by 4 sources" }),
	).toBeVisible();
	// The article's own feeds are on its line in the story, not twice.
	const article = page.getByRole("region", { name: "Article", exact: true });
	await expect(article).not.toContainText("also on");
	// The lead, then the articles that joined it, this one among them.
	const lead = story.getByRole("listitem").first();
	await expect(lead.locator(":scope > div")).toContainText("Ars Technica");
	await expect(lead.getByRole("listitem")).toHaveCount(2);
	await expect(lead.getByRole("listitem").first()).toContainText(
		"Le Monde, Lobsters, the computing-focused communityThis article",
	);
	// They wrap rather than being cut, as they did under the title.
	const current = lead
		.getByRole("listitem")
		.first()
		.getByText("Le Monde, Lobsters, the computing-focused community");
	// Not cut: an inline box can't clip its text, a block one mustn't.
	expect(
		await current.evaluate(
			(node) =>
				getComputedStyle(node).display === "inline" ||
				node.scrollWidth <= node.clientWidth,
		),
	).toBe(true);
	await expect(story.getByRole("link")).toHaveCount(2);
	await expect(
		story.getByRole("link", { name: "Kernel 6.18 is out" }),
	).toHaveAttribute("href", "/item/3");
	await expect(story.getByRole("button")).toHaveCount(2);
	await story.scrollIntoViewIfNeeded();
	await expectAccessibleInBothSchemes(page, {
		include: '[aria-label="Article"]',
		screenshot: "story-reader",
	});

	await story
		.getByRole("button", { name: "Unlink from this story: Kernel 6.18 is out" })
		.click();
	await expect(story.getByRole("listitem")).toHaveCount(2);
	expect(split).toEqual([3]);
	await expect(page.getByText("Unlinked from this story.")).toBeVisible();
	await expect(
		story.getByRole("heading", { name: "Covered by 3 sources" }),
	).toBeFocused();
	// Unlinking the lead leaves this article alone: no story to show.
	await story
		.getByRole("button", {
			name: "Unlink from this story: Linux 6.18 cuts idle power use on laptops",
		})
		.click();
	await expect(story).toHaveCount(0);
	// Alone, the article names its other feeds on its source line again.
	await expect(article).toContainText(
		"Le Monde· also on Lobsters, the computing-focused community",
	);
	await expect(
		page.getByRole("heading", { level: 2, name: /^Le noyau Linux/ }),
	).toBeFocused();
});
