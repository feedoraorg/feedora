// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import type {
	ArticleSummary,
	DiscussionSummary,
	Item,
	ItemRow,
} from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { DEFAULT_SETTINGS, serveStatus } from "./status";

const ITEM: Item = {
	id: 1,
	title: "Le noyau Linux 6.18 améliore la gestion de l'énergie",
	url: "https://feedora.example.com/1",
	author: null,
	published_at: "2026-11-03T09:30:00Z",
	first_seen_at: "2026-11-03T09:45:00Z",
	listed_at: "2026-11-03T09:30:00Z",
	sources: [
		{
			id: 1,
			title: "Hacker News",
			comments_url: "https://news.ycombinator.com/item?id=42",
			comments_site: "Hacker News",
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
	expected_seconds: 100,
	read: true,
	starred: false,
	picked: false,
	feedback: null,
	summary: null,
	has_discussion: true,
	discussion_summary: null,
	translations: [],
	story: [],
	topics: [],
	highlights: [],
};

const SUMMARY: ArticleSummary = {
	tldr: "Le noyau 6.18 consomme moins en veille.",
	points: ["Un nouveau pilote"],
	lang: "fr",
	model: "gpt-5-mini",
	created_at: "2026-11-11T10:00:00Z",
	other_language: false,
	detail: "medium",
	other_detail: false,
	text_changed: false,
	shortened: false,
};

// As the prompt asks for it: viewpoints, then corrections.
const TEXT = `- La plupart saluent le gain d'autonomie
- Certains doutent des chiffres annoncés
Corrections et contexte :
- Le pilote Wi-Fi existait déjà en option`;

const DISCUSSION: DiscussionSummary = {
	text: TEXT,
	lang: "fr",
	model: "gpt-5-mini",
	created_at: "2026-11-11T10:05:00Z",
	other_language: false,
	detail: "medium",
	other_detail: false,
	shortened: false,
};

function events(...list: [string, unknown][]): string {
	return list
		.map(([name, data]) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`)
		.join("");
}

const FETCHING: [string, unknown] = ["step", { step: "fetching" }];

/** The stream the server sends: its steps, the text in two chunks, then
    `done`. */
function stream(summary: DiscussionSummary = DISCUSSION): string {
	const half = Math.floor(summary.text.length / 2);
	return events(
		FETCHING,
		["step", { step: "writing" }],
		["delta", { text: summary.text.slice(0, half) }],
		["delta", { text: summary.text.slice(half) }],
		["done", { tokens_in: 900, tokens_out: 80, cost: null, summary }],
	);
}

/** A stream that fails once the threads are fetched. */
function failed(code: string, detail: string): string {
	return events(FETCHING, ["error", { code, detail }]);
}

type Answer =
	| { body: string; delay?: number }
	| { status: number; code: string; detail: string };

/** Serves the article and answers each discussion summary request with the
    next of `answers`, recording the requests. */
async function serve(page: Page, item: Item, answers: Answer[] = []) {
	const row: ItemRow = {
		id: item.id,
		title: item.title,
		url: item.url,
		sources: [{ id: 1, title: "Hacker News" }],
		published_at: null,
		first_seen_at: new Date().toISOString(),
		listed_at: new Date().toISOString(),
		read: item.read,
		starred: item.starred,
		picked: false,
		label: null,
		story_others: 0,
		picture: null,
	};
	await serveStatus(
		page,
		{ time_zone: "Europe/Paris", topic_suggestions: 0 },
		[],
		{
			items: [row],
			next_cursor: null,
			newest: "newest-1",
		},
	);
	await page.route("/api/settings", (route) =>
		route.fulfill({
			json: {
				...DEFAULT_SETTINGS,
				ai_output_language: { tag: "fr", name: "French" },
			},
		}),
	);
	await page.route(`/api/items/${item.id}`, (route) =>
		route.fulfill({ json: item }),
	);
	await page.route(`/api/items/${item.id}/summary/size`, (route) =>
		route.fulfill({ json: { tokens: 1200, cost: 0.02 } }),
	);
	let asked = 0;
	const bodies: unknown[] = [];
	await page.route(
		`/api/items/${item.id}/discussion-summary`,
		async (route) => {
			const answer = answers[Math.min(asked, answers.length - 1)];
			asked += 1;
			bodies.push(route.request().postDataJSON());
			if (!answer) throw new Error("No answer");
			if ("status" in answer) {
				return route.fulfill({
					status: answer.status,
					contentType: "application/problem+json",
					json: { code: answer.code, detail: answer.detail },
				});
			}
			if (answer.delay) await new Promise((r) => setTimeout(r, answer.delay));
			return route.fulfill({
				contentType: "text/event-stream",
				body: answer.body,
			});
		},
	);
	return { asked: () => asked, bodies };
}

function reader(page: Page) {
	return page.getByRole("region", { name: "Article", exact: true });
}

function summaryCard(page: Page) {
	return reader(page).getByRole("tabpanel", {
		name: "Article",
		exact: true,
	});
}

function discussionPart(page: Page) {
	return reader(page).getByRole("tabpanel", {
		name: "Discussion",
		exact: true,
	});
}

function discussionTab(page: Page) {
	return reader(page).getByRole("tab", { name: "Discussion" });
}

async function openMenu(page: Page) {
	await page.getByRole("button", { name: "More actions" }).click();
	return page.getByRole("menu");
}

/** Its tab, then the tab's Summarize. */
async function summarizeDiscussion(page: Page) {
	await discussionTab(page).click();
	await reader(page)
		.getByRole("tabpanel")
		.getByRole("button", { name: "Summarize" })
		.click();
}

test("the Discussion tab shows only for an article with a discussion", async ({
	page,
}) => {
	await serve(page, { ...ITEM, has_discussion: false });
	await page.goto("/item/1");
	await expect(reader(page).getByText(/consomme moins/)).toBeVisible();
	await expect(
		reader(page).getByRole("tab", { name: "Article" }),
	).toBeVisible();
	await expect(discussionTab(page)).toHaveCount(0);
});

test("the ⋯ menu no longer summarizes the discussion", async ({ page }) => {
	await serve(page, ITEM);
	await page.goto("/item/1");
	await expect(discussionTab(page)).toBeVisible();
	const menu = await openMenu(page);
	await expect(
		menu.getByRole("menuitem", { name: "Copy as Markdown" }),
	).toBeVisible();
	await expect(
		menu.getByRole("menuitem", { name: "Summarize discussion" }),
	).toHaveCount(0);
});

test("Summarize discussion streams into its panel, beside the article's", async ({
	page,
}) => {
	const { asked } = await serve(page, { ...ITEM, summary: SUMMARY }, [
		{ body: stream(), delay: 300 },
	]);
	await page.goto("/item/1");
	const card = summaryCard(page);
	await expect(card.getByText(SUMMARY.tldr)).toBeVisible();
	// Not summarized yet, its tab says so without calling a model, and its
	// Summarize discussion writes it in place of the article's.
	const tab = discussionTab(page);
	await tab.click();
	await expect(tab).toHaveAttribute("aria-selected", "true");
	await expect(card).toHaveCount(0);
	await expect(
		reader(page).getByText("The comments aren't summarized yet."),
	).toBeVisible();
	expect(asked()).toBe(0);
	await reader(page)
		.getByRole("tabpanel")
		.getByRole("button", { name: "Summarize" })
		.click();
	const part = discussionPart(page);
	await expect(part.getByRole("listitem")).toHaveText([
		"La plupart saluent le gain d'autonomie",
		"Certains doutent des chiffres annoncés",
		"Le pilote Wi-Fi existait déjà en option",
	]);
	await expect(part.getByText("Corrections et contexte :")).toBeVisible();
	await expect(part.locator('[lang="fr"]')).toContainText("autonomie");
	await expect(part.locator('[aria-busy="true"]')).toHaveCount(0);
	await expect(part.getByRole("button", { name: "Summarize" })).toHaveCount(0);
	expect(asked()).toBe(1);
	await expectAccessibleInBothSchemes(page, {
		screenshot: "discussion-summary",
	});

	// One panel at a time; switching calls nothing.
	await reader(page).getByRole("tab", { name: "Article" }).click();
	await expect(part).toHaveCount(0);
	await expect(card.getByText(SUMMARY.tldr)).toBeVisible();
	await tab.click();
	await expect(part.getByRole("listitem")).toHaveCount(3);
	expect(asked()).toBe(1);
});

test("an article always opens on its Article tab", async ({ page }) => {
	await serve(page, {
		...ITEM,
		summary: SUMMARY,
		discussion_summary: DISCUSSION,
	});
	await page.goto("/item/1");
	await expect(summaryCard(page).getByText(SUMMARY.tldr)).toBeVisible();
	await discussionTab(page).click();
	await expect(discussionPart(page).getByRole("listitem")).toHaveCount(3);

	// The tab chosen before is not kept.
	const article = reader(page).getByRole("tab", { name: "Article" });
	await page.reload();
	await expect(article).toHaveAttribute("aria-selected", "true");
	await expect(summaryCard(page).getByText(SUMMARY.tldr)).toBeVisible();

	// Nor does a discussion summary alone select its tab.
	await page.unrouteAll({ behavior: "ignoreErrors" });
	await serve(page, { ...ITEM, discussion_summary: DISCUSSION });
	await page.reload();
	await expect(article).toHaveAttribute("aria-selected", "true");
});

test("Summarize selects the Summary tab and writes the article's", async ({
	page,
}) => {
	await serve(page, { ...ITEM, discussion_summary: DISCUSSION });
	await page.route("/api/items/1/summary", (route) =>
		route.fulfill({
			contentType: "text/event-stream",
			body: events(
				["delta", { text: `${SUMMARY.tldr}\n- Un point` }],
				["done", { tokens_in: 1, tokens_out: 1, cost: null, summary: SUMMARY }],
			),
		}),
	);
	await page.goto("/item/1");
	await discussionTab(page).click();
	await expect(discussionTab(page)).toHaveAttribute("aria-selected", "true");
	await page
		.getByRole("toolbar", { name: "Article actions" })
		.getByRole("button", { name: "Summarize" })
		.click();
	await expect(
		reader(page).getByRole("tab", { name: "Article" }),
	).toHaveAttribute("aria-selected", "true");
	await expect(summaryCard(page).getByText(SUMMARY.tldr)).toBeVisible();
});

test("a discussion summary's Markdown is rendered", async ({ page }) => {
	const text =
		"* Most **praise** the *battery* gain\n  - with [the numbers](https://e.example/n)\n" +
		"**Corrections et contexte :**\n- The driver existed";
	await serve(page, ITEM, [{ body: stream({ ...DISCUSSION, text }) }]);
	await page.goto("/item/1");
	await summarizeDiscussion(page);
	const part = discussionPart(page);
	await expect(part.locator("li strong")).toHaveText("praise");
	await expect(part.locator("em")).toHaveText("battery");
	await expect(part.getByRole("link", { name: "the numbers" })).toHaveAttribute(
		"href",
		"https://e.example/n",
	);
	// The corrections' line is a paragraph of its own, not part of a point.
	await expect(part.locator("p > strong")).toHaveText(
		"Corrections et contexte :",
	);
	await expect(part.locator("ul ul > li")).toHaveCount(1);
	await expect(part).not.toContainText("**");
	await expectAccessibleInBothSchemes(page, {
		screenshot: "discussion-markdown",
	});
});

test("a stored discussion summary shows with Regenerate, and its shortened label", async ({
	page,
}) => {
	const { asked } = await serve(
		page,
		{ ...ITEM, discussion_summary: { ...DISCUSSION, shortened: true } },
		[{ body: stream({ ...DISCUSSION, text: "- Un autre avis" }) }],
	);
	await page.goto("/item/1");
	await discussionTab(page).click();
	const part = discussionPart(page);
	await expect(part.getByRole("listitem")).toHaveCount(3);
	await expect(part.getByText("Not every comment fit the model")).toBeVisible();
	await reader(page)
		.getByRole("region", { name: "Summaries" })
		.getByRole("button", { name: "Regenerate discussion summary" })
		.click();
	await expect(part.getByRole("listitem")).toHaveText(["Un autre avis"]);
	await expect(part.getByText(/Not every comment/)).toHaveCount(0);
	expect(asked()).toBe(1);
});

test("a failed discussion summary says why, with Retry", async ({ page }) => {
	await serve(page, ITEM, [
		{
			body: failed(
				"discussion_unreachable",
				"Hacker News didn't answer: try again.",
			),
		},
		{ body: stream() },
	]);
	await page.goto("/item/1");
	await summarizeDiscussion(page);
	const part = discussionPart(page);
	await expect(part.getByRole("alert")).toHaveText(
		"Hacker News didn't answer. Try again.",
	);
	await expectAccessibleInBothSchemes(page, {
		screenshot: "discussion-summary-error",
	});
	await part.getByRole("button", { name: "Retry" }).click();
	await expect(part.getByRole("listitem")).toHaveCount(3);
	await expect(part.getByRole("alert")).toHaveCount(0);
});

test("signed out of the discussion's site, it links to the signed-in browser", async ({
	page,
}) => {
	await serve(page, ITEM, [
		{
			body: failed(
				"discussion_needs_sign_in",
				"Sign in to the discussion's site in the signed-in browser, then try again.",
			),
		},
	]);
	await page.goto("/item/1");
	await summarizeDiscussion(page);
	const part = discussionPart(page);
	await expect(part.getByRole("alert")).toContainText(
		"Sign in to the discussion's site in the signed-in browser",
	);
	await expect(
		part.getByRole("link", { name: "Signed-in browser" }),
	).toHaveAttribute("href", "/settings#browser");
	await expect(part.getByRole("button", { name: "Retry" })).toBeVisible();
});

test("a thread removed from its site says so, without Retry", async ({
	page,
}) => {
	await serve(page, ITEM, [
		{
			body: failed(
				"discussion_removed",
				"This discussion was removed from Hacker News.",
			),
		},
	]);
	await page.goto("/item/1");
	await summarizeDiscussion(page);
	const part = discussionPart(page);
	await expect(part.getByRole("alert")).toHaveText(
		"This discussion was removed from Hacker News.",
	);
	// The site won't bring it back.
	await expect(part.getByRole("button", { name: "Retry" })).toHaveCount(0);
	await expectAccessibleInBothSchemes(page, {
		screenshot: "discussion-summary-removed",
	});
});

test("a big discussion asks first, with its size, then runs or is left", async ({
	page,
}) => {
	const confirm = events(FETCHING, ["confirm", { tokens: 970838, cost: 0.49 }]);
	const { asked, bodies } = await serve(page, ITEM, [
		{ body: confirm },
		{ body: stream({ ...DISCUSSION, tokens: 970838, cost: 0.488 }) },
		{ body: confirm },
	]);
	await page.goto("/item/1");
	await summarizeDiscussion(page);
	const part = discussionPart(page);
	await expect(
		part.getByText(
			"This discussion makes a long prompt: an estimated 970,838 tokens, $0.49. Summarize it?",
		),
	).toBeVisible();
	await expectAccessibleInBothSchemes(page, {
		screenshot: "discussion-summary-asks",
	});
	await part.getByRole("button", { name: "Summarize" }).click();
	await expect(part.getByRole("listitem")).toHaveCount(3);
	await expect(part.getByText("Used 970,838 tokens, $0.49")).toBeVisible();
	expect(bodies).toEqual([null, { confirmed: true }]);
	// Asked again, Not now leaves the stored summary as it was.
	await reader(page)
		.getByRole("region", { name: "Summaries" })
		.getByRole("button", { name: "Regenerate discussion summary" })
		.click();
	await part.getByRole("button", { name: "Not now" }).click();
	await expect(part.getByText(/This discussion is long/)).toHaveCount(0);
	await expect(part.getByRole("listitem")).toHaveCount(3);
	expect(asked()).toBe(3);
});
