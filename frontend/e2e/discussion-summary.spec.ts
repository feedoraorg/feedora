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
	sources: [
		{
			id: 1,
			title: "Hacker News",
			comments_url: "https://news.ycombinator.com/item?id=42",
		},
	],
	text: "Le noyau consomme moins d'énergie en veille.",
	content_from: "page",
	has_feed_text: false,
	lang: "fr",
	expected_seconds: 100,
	read: true,
	starred: false,
	feedback: null,
	summary: null,
	has_discussion: true,
	discussion_summary: null,
};

const SUMMARY: ArticleSummary = {
	tldr: "Le noyau 6.18 consomme moins en veille.",
	points: ["Un nouveau pilote"],
	lang: "fr",
	model: "gpt-5-mini",
	created_at: "2026-11-11T10:00:00Z",
	other_language: false,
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
	shortened: false,
};

/** The stream the server sends: the text in two chunks, then `done`. */
function stream(summary: DiscussionSummary = DISCUSSION): string {
	const half = Math.floor(summary.text.length / 2);
	const events: [string, unknown][] = [
		["delta", { text: summary.text.slice(0, half) }],
		["delta", { text: summary.text.slice(half) }],
		["done", { tokens_in: 900, tokens_out: 80, cost: null, summary }],
	];
	return events
		.map(([name, data]) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`)
		.join("");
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
		read: item.read,
		starred: item.starred,
		label: null,
	};
	await serveStatus(page, { time_zone: "Europe/Paris" }, [], {
		items: [row],
		next_cursor: null,
		newest: "newest-1",
	});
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
	let asked = 0;
	await page.route(
		`/api/items/${item.id}/discussion-summary`,
		async (route) => {
			const answer = answers[Math.min(asked, answers.length - 1)];
			asked += 1;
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
	return { asked: () => asked };
}

function reader(page: Page) {
	return page.getByRole("region", { name: "Article", exact: true });
}

async function openMenu(page: Page) {
	await page.getByRole("button", { name: "More actions" }).click();
	return page.getByRole("menu");
}

test("Summarize discussion is in the ⋯ menu only for an article with an HN thread", async ({
	page,
}) => {
	await serve(page, { ...ITEM, has_discussion: false });
	await page.goto("/item/1");
	await expect(reader(page).getByText(/consomme moins/)).toBeVisible();
	const menu = await openMenu(page);
	await expect(
		menu.getByRole("menuitem", { name: "Copy as Markdown" }),
	).toBeVisible();
	await expect(
		menu.getByRole("menuitem", { name: "Summarize discussion" }),
	).toHaveCount(0);
});

test("Summarize discussion streams a card after the summary card", async ({
	page,
}) => {
	const { asked } = await serve(page, { ...ITEM, summary: SUMMARY }, [
		{ body: stream(), delay: 300 },
	]);
	await page.goto("/item/1");
	const article = reader(page);
	await expect(article.getByText(SUMMARY.tldr)).toBeVisible();
	const menu = await openMenu(page);
	await menu.getByRole("menuitem", { name: "Summarize discussion" }).click();
	const card = article.getByRole("region", { name: "Discussion summary" });
	await expect(card.getByRole("listitem")).toHaveText([
		"La plupart saluent le gain d'autonomie",
		"Certains doutent des chiffres annoncés",
		"Le pilote Wi-Fi existait déjà en option",
	]);
	await expect(card.getByText("Corrections et contexte :")).toBeVisible();
	await expect(card.locator('[lang="fr"]')).toContainText("autonomie");
	await expect(card.locator('[aria-busy="true"]')).toHaveCount(0);
	// After the article's summary.
	const summary = article.getByRole("region", { name: "Summary", exact: true });
	expect(
		await summary.evaluate(
			(first, second) =>
				first.compareDocumentPosition(second as Node) &
				Node.DOCUMENT_POSITION_FOLLOWING,
			await card.elementHandle(),
		),
	).toBeTruthy();
	expect(asked()).toBe(1);
	await expectAccessibleInBothSchemes(page, {
		screenshot: "discussion-summary",
	});

	// Folding it leaves the article's summary open.
	const toggle = card.getByRole("button", {
		name: "Discussion summary",
		exact: true,
	});
	await toggle.click();
	await expect(toggle).toHaveAttribute("aria-expanded", "false");
	await expect(card.getByRole("listitem")).toHaveCount(0);
	await expect(article.getByText(SUMMARY.tldr)).toBeVisible();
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
	const card = reader(page).getByRole("region", { name: "Discussion summary" });
	await expect(card.getByRole("listitem")).toHaveCount(3);
	await expect(
		card.getByText("Only the earliest comments fit the model"),
	).toBeVisible();
	await card
		.getByRole("button", { name: "Regenerate discussion summary" })
		.click();
	await expect(card.getByRole("listitem")).toHaveText(["Un autre avis"]);
	await expect(card.getByText(/earliest comments/)).toHaveCount(0);
	expect(asked()).toBe(1);
});

test("a failed discussion summary says why, with Retry", async ({ page }) => {
	await serve(page, ITEM, [
		{
			status: 502,
			code: "discussion_unreachable",
			detail: "Hacker News didn't answer: try again.",
		},
		{ body: stream() },
	]);
	await page.goto("/item/1");
	const menu = await openMenu(page);
	await menu.getByRole("menuitem", { name: "Summarize discussion" }).click();
	const card = reader(page).getByRole("region", { name: "Discussion summary" });
	await expect(card.getByRole("alert")).toHaveText(
		"Hacker News didn't answer. Try again.",
	);
	await expectAccessibleInBothSchemes(page, {
		screenshot: "discussion-summary-error",
	});
	await card.getByRole("button", { name: "Retry" }).click();
	await expect(card.getByRole("listitem")).toHaveCount(3);
	await expect(card.getByRole("alert")).toHaveCount(0);
});
