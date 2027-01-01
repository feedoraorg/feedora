// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import type { ArticleSummary, Item, ItemRow } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { DEFAULT_SETTINGS, serveStatus } from "./status";

const TEXT = `Le noyau consomme moins d'énergie en veille.

Un nouveau pilote arrive aussi.`;

const ITEM: Item = {
	id: 1,
	title: "Le noyau Linux 6.18 améliore la gestion de l'énergie",
	url: "https://feedora.example.com/1",
	author: null,
	published_at: "2026-11-03T09:30:00Z",
	first_seen_at: "2026-11-03T09:45:00Z",
	listed_at: "2026-11-03T09:30:00Z",
	sources: [
		{ id: 1, title: "Le Monde", comments_url: null, comments_site: null },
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
	read: true,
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

// As long as a real one: 3 sentences, then 5 points.
const LONG: ArticleSummary = {
	tldr: "Le noyau Linux 6.18 réduit nettement la consommation d'énergie des portables en veille. Les pilotes graphiques et réseau coupent plus tôt les composants inutilisés. Les premiers tests annoncent jusqu'à 15 % d'autonomie en plus.",
	points: [
		"La veille profonde s'active désormais sur la plupart des processeurs récents",
		"Un nouveau pilote gère l'alimentation des puces Wi-Fi les plus courantes",
		"Les écrans à fréquence variable descendent à 1 Hz quand rien ne bouge",
		"Les distributions intégreront cette version au printemps prochain",
		"Quelques anciens modèles perdent la prise en charge de la mise en veille",
	],
	lang: "fr",
	model: "gpt-5-mini",
	created_at: "2026-11-11T10:00:00Z",
	other_language: false,
	detail: "medium",
	other_detail: false,
	text_changed: false,
	shortened: false,
};

const SUMMARY: ArticleSummary = {
	tldr: "Le noyau 6.18 consomme moins en veille.",
	points: ["Un nouveau pilote", "Moins d'énergie en veille"],
	lang: "fr",
	model: "gpt-5-mini",
	created_at: "2026-11-11T10:00:00Z",
	other_language: false,
	detail: "medium",
	other_detail: false,
	text_changed: false,
	shortened: false,
};

/** The stream the server sends: the summary's text in two chunks, then
    `done` with it stored. */
function stream(summary: ArticleSummary = SUMMARY): string {
	const text = `${summary.tldr}\n${summary.points.map((p) => `- ${p}`).join("\n")}`;
	const half = Math.floor(text.length / 2);
	const events: [string, unknown][] = [
		["delta", { text: text.slice(0, half) }],
		["delta", { text: text.slice(half) }],
		["done", { tokens_in: 100, tokens_out: 40, cost: null, summary }],
	];
	return events
		.map(([name, data]) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`)
		.join("");
}

type Answer =
	| { body: string; delay?: number; after?: Promise<void> }
	| { status: number; code: string; detail: string };

/** Serves the article and answers each summary request with the next of
    `answers`, recording the requests. */
async function serve(
	page: Page,
	item: Item,
	answers: Answer[],
	{ hasModel = true } = {},
) {
	const row: ItemRow = {
		id: item.id,
		title: item.title,
		url: item.url,
		sources: [{ id: 1, title: "Le Monde" }],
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
		{ time_zone: "Europe/Paris", topic_suggestions: hasModel ? 0 : null },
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
	let sized = 0;
	await page.route(`/api/items/${item.id}/summary/size`, (route) => {
		sized += 1;
		return route.fulfill({ json: { tokens: 1200, cost: 0.02 } });
	});
	let asked = 0;
	const bodies: unknown[] = [];
	await page.route(`/api/items/${item.id}/summary`, async (route) => {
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
		await answer.after;
		return route.fulfill({
			contentType: "text/event-stream",
			body: answer.body,
		});
	});
	return { asked: () => asked, sized: () => sized, bodies };
}

function reader(page: Page) {
	return page.getByRole("region", { name: "Article", exact: true });
}

function summarize(page: Page) {
	return page
		.getByRole("toolbar", { name: "Article actions" })
		.getByRole("button", { name: /^(Summarize|Regenerate summary)$/ });
}

test("Summarize streams the summary into a card above the text", async ({
	page,
}) => {
	const { asked } = await serve(page, ITEM, [
		{ body: stream(LONG), delay: 600 },
	]);
	await page.goto("/item/1");
	const article = reader(page);
	await expect(article.getByText(/consomme moins d'énergie/)).toBeVisible();
	// The Article tab, empty, holds no summary yet.
	await expect(
		article.getByRole("tabpanel", { name: "Article" }).getByRole("listitem"),
	).toHaveCount(0);
	// It is selected, and says what it would cost.
	await expect(article.getByRole("tab", { name: "Article" })).toHaveAttribute(
		"aria-selected",
		"true",
	);
	const line = article.getByText(
		"Not summarized yet: about 1,200 tokens, $0.02.",
	);
	await expect(line).toBeVisible();
	// Summarize has its own row under the line, at every width.
	const lineBox = await line.boundingBox();
	const buttonBox = await article
		.getByRole("tabpanel", { name: "Article" })
		.getByRole("button", { name: "Summarize" })
		.boundingBox();
	expect(buttonBox?.y).toBeGreaterThanOrEqual(
		(lineBox?.y ?? 0) + (lineBox?.height ?? 0),
	);
	// Layout shifts after the click: the card keeps a full summary's room
	// while it streams.
	await page.evaluate(() => {
		const shifts: number[] = [];
		(window as unknown as { shifts: number[] }).shifts = shifts;
		new PerformanceObserver((list) => {
			for (const entry of list.getEntries() as (PerformanceEntry & {
				value: number;
				hadRecentInput: boolean;
			})[]) {
				// As CLS counts them: not those right after the click.
				if (!entry.hadRecentInput) shifts.push(entry.value);
			}
		}).observe({ type: "layout-shift" });
	});

	await summarize(page).click();
	const card = article.getByRole("tabpanel", { name: "Article" });
	await expect(card).toBeVisible();
	await expect(card.getByText(LONG.tldr)).toBeVisible();
	await expect(card.getByRole("listitem")).toHaveText(LONG.points);
	await expect(card.locator('[lang="fr"]')).toContainText(LONG.tldr);
	await expect(card.locator('[aria-busy="true"]')).toHaveCount(0);
	// None while it streams; one as it ends, the card giving back the room
	// a full summary would take beyond this one's (0.013 on a phone).
	const shifts = await page.evaluate(
		() => (window as unknown as { shifts: number[] }).shifts,
	);
	expect(shifts.length).toBeLessThanOrEqual(1);
	expect(shifts.every((shift) => shift < 0.05)).toBe(true);
	await expectAccessibleInBothSchemes(page, { screenshot: "summary" });
	// Shown whole, above the article's text.
	const [cardBox, textBox] = await Promise.all([
		card.boundingBox(),
		article.getByText(/consomme moins d'énergie/).boundingBox(),
	]);
	expect((cardBox?.y ?? 0) + (cardBox?.height ?? 0)).toBeLessThanOrEqual(
		textBox?.y ?? 0,
	);
	expect(asked()).toBe(1);
});

test("without a text model the tabs wait for Summarize, which says how to set one up", async ({
	page,
}) => {
	const failed = {
		status: 409,
		code: "ai_not_configured",
		detail: "Set up Text generation in Settings first.",
	};
	await serve(page, ITEM, [failed], { hasModel: false });
	await page.goto("/item/1");
	const article = reader(page);
	await expect(article.getByText(/consomme moins/).first()).toBeVisible();
	await expect(article.getByRole("tab")).toHaveCount(0);
	await summarize(page).click();
	await expect(
		article.getByRole("tabpanel", { name: "Article" }).getByRole("link"),
	).not.toHaveCount(0);
});

test("the empty Summary tab's Summarize writes the summary", async ({
	page,
}) => {
	const { asked } = await serve(page, ITEM, [{ body: stream() }]);
	await page.goto("/item/1");
	const article = reader(page);
	await article
		.getByRole("tabpanel")
		.getByRole("button", { name: "Summarize" })
		.click();
	await expect(
		article.getByRole("tabpanel", { name: "Article" }).getByText(SUMMARY.tldr),
	).toBeVisible();
	expect(asked()).toBe(1);
});

test("a short summary gives back the room the card kept while it streamed", async ({
	page,
}) => {
	await serve(page, ITEM, [{ body: stream(SUMMARY), delay: 600 }]);
	await page.goto("/item/1");
	const article = reader(page);
	await summarize(page).click();
	const card = article.getByRole("tabpanel", { name: "Article" });
	const content = card.locator("[data-reserved]");
	// Held at a full summary's height while it streams…
	await expect(content).toHaveCount(1);
	await expect(card.getByRole("listitem")).toHaveText(SUMMARY.points);
	// …and no taller than the summary once it ends.
	await expect(content).toHaveCount(0);
	const written = card.locator('[lang="fr"]');
	const [cardBox, textBox] = await Promise.all([
		card.boundingBox(),
		written.boundingBox(),
	]);
	if (!cardBox || !textBox) throw new Error("No card");
	expect(
		cardBox.y + cardBox.height - (textBox.y + textBox.height),
	).toBeLessThan(60);
});

test("a stored summary shows with Regenerate, and its shortened label", async ({
	page,
}) => {
	const { asked } = await serve(
		page,
		{ ...ITEM, summary: { ...SUMMARY, shortened: true } },
		[{ body: stream({ ...SUMMARY, tldr: "Un autre résumé." }) }],
	);
	await page.goto("/item/1");
	const card = reader(page).getByRole("tabpanel", { name: "Article" });
	await expect(card.getByText(SUMMARY.tldr)).toBeVisible();
	await expect(card.getByText("Article shortened for AI")).toBeVisible();
	await reader(page)
		.getByRole("region", { name: "Summaries" })
		.getByRole("button", { name: "Regenerate summary" })
		.click();
	await expect(card.getByText("Un autre résumé.")).toBeVisible();
	await expect(card.getByText("Article shortened for AI")).toHaveCount(0);
	expect(asked()).toBe(1);
});

test("both summary tabs and their buttons fit a phone's width", async ({
	page,
}) => {
	await serve(page, { ...ITEM, summary: SUMMARY, has_discussion: true }, []);
	await page.goto("/item/1");
	const summaries = reader(page).getByRole("region", { name: "Summaries" });
	await expect(
		summaries.getByRole("tab", { name: "Discussion" }),
	).toBeVisible();
	// The tabs scroll sideways where they don't fit, never the card.
	await expect(
		summaries.getByRole("button", { name: "Regenerate summary" }),
	).toBeInViewport({ ratio: 1 });
	const card = await summaries.boundingBox();
	expect((card?.x ?? 0) + (card?.width ?? 0)).toBeLessThanOrEqual(
		page.viewportSize()?.width ?? 0,
	);
});

test.describe("in French", () => {
	test.use({ locale: "fr-FR" });

	test("the narrowest phone shows both tab names whole", async ({ page }) => {
		await page.setViewportSize({ width: 320, height: 640 });
		await serve(page, { ...ITEM, summary: SUMMARY, has_discussion: true }, []);
		await page.goto("/item/1");
		const tabs = page.getByRole("tablist").filter({ hasText: "Article" });
		await expect(tabs.getByRole("tab")).toHaveCount(2);
		await expect(tabs.getByRole("tab").last()).toBeInViewport({ ratio: 1 });
		expect(
			await tabs.evaluate((list) => list.scrollWidth - list.clientWidth),
		).toBeLessThanOrEqual(0);
	});
});

test("Shift+S summarizes the open article", async ({ page, isMobile }) => {
	test.skip(isMobile, "Keyboard shortcuts run on the desktop");
	await serve(page, ITEM, [{ body: stream() }]);
	await page.goto("/item/1");
	await expect(reader(page).getByText(/consomme moins/)).toBeVisible();
	await page.keyboard.press("Shift+S");
	await expect(
		reader(page)
			.getByRole("tabpanel", { name: "Article" })
			.getByText(SUMMARY.tldr),
	).toBeVisible();
});

test("Summarize scrolls to the card when its top is out of view", async ({
	page,
}) => {
	// At once, to measure where it lands.
	await page.emulateMedia({ reducedMotion: "reduce" });
	const text = Array.from({ length: 40 }, () => TEXT).join("\n\n");
	await serve(page, { ...ITEM, text }, [{ body: stream() }]);
	await page.goto("/item/1");
	const pane = reader(page);
	await expect(pane.getByText(/consomme moins/).first()).toBeVisible();
	const button = summarize(page);

	// In view already: nothing moves.
	await button.click();
	const card = pane.getByRole("tabpanel", { name: "Article" });
	await expect(card.getByText(SUMMARY.tldr)).toBeVisible();
	expect(await pane.evaluate((p) => p.scrollTop)).toBe(0);
	// Another press writes it again, and says so.
	await expect(button).toHaveAccessibleName("Regenerate summary");

	// Scrolled into the text: the card's top lands under the toolbar.
	await pane.evaluate((p) => p.scrollTo(0, p.scrollHeight));
	await expect(card).not.toBeInViewport();
	await button.click();
	await expect(card).toBeInViewport();
	const bar = await page
		.getByRole("toolbar", { name: /^Article (actions|options)$/ })
		.first()
		.boundingBox();
	const box = await card.boundingBox();
	expect(box?.y).toBeGreaterThanOrEqual((bar?.y ?? 0) + (bar?.height ?? 0));
	// Focus stays on the button pressed.
	if (!(await page.evaluate(() => matchMedia("(pointer: coarse)").matches)))
		await expect(button).toBeFocused();
});

test("a failed summary says why, with Retry", async ({ page }) => {
	await serve(page, ITEM, [
		{
			body: 'event: error\ndata: {"code": "ai_spending_limit", "detail": "It refused."}\n\n',
		},
		{
			status: 409,
			code: "ai_not_configured",
			detail: "Set up Text generation in Settings first.",
		},
		{ body: stream() },
	]);
	await page.goto("/item/1");
	await summarize(page).click();
	const card = reader(page).getByRole("tabpanel", { name: "Article" });
	await expect(card.getByRole("alert")).toHaveText(
		/Your AI provider refused: spending limit or credit reached/,
	);
	await card.getByRole("button", { name: "Retry" }).click();
	// Retry goes away as the summary is written again: its tab keeps the
	// focus.
	await expect(
		reader(page).getByRole("tab", { name: "Article" }),
	).toBeFocused();
	await expect(card.getByRole("alert")).toContainText(
		"Summaries need an AI provider and a Text generation model.",
	);
	await expect(
		card.getByRole("link", { name: "AI providers" }),
	).toHaveAttribute("href", "/settings#providers");
	await expect(card.getByRole("link", { name: "AI models" })).toHaveAttribute(
		"href",
		"/settings#models",
	);
	await expectAccessibleInBothSchemes(page, { screenshot: "summary-error" });
	await card.getByRole("button", { name: "Retry" }).click();
	await expect(card.getByText(SUMMARY.tldr)).toBeVisible();
	await expect(card.getByRole("alert")).toHaveCount(0);
});

test("a summary names its model once Show the model is chosen", async ({
	page,
}) => {
	await page.addInitScript(() =>
		localStorage.setItem("feedora.model.shown", "1"),
	);
	await serve(page, { ...ITEM, summary: SUMMARY }, [{ body: stream() }]);
	await page.goto("/item/1");
	const card = reader(page).getByRole("tabpanel", { name: "Article" });
	// Named once, beside Change model on the note under the summary; its
	// tab names the panel, so it has no heading of its own.
	await expect(card.getByText("gpt-5-mini", { exact: true })).toHaveCount(1);
	await expect(card.getByRole("heading")).toHaveCount(0);
	await expect(card.locator("p").last()).toHaveText(
		/ · gpt-5-mini · Change model$/,
	);
	await expect(
		card.getByRole("link", { name: "Change model" }),
	).toHaveAttribute("href", "/settings#models");
});

test("a summary in another language or of an older text offers Regenerate", async ({
	page,
}) => {
	const { asked } = await serve(
		page,
		{
			...ITEM,
			summary: {
				...SUMMARY,
				lang: "en",
				other_language: true,
				text_changed: true,
			},
		},
		[{ body: stream() }],
	);
	await page.goto("/item/1");
	const card = reader(page).getByRole("tabpanel", { name: "Article" });
	await expect(card.locator('[lang="en"]')).toContainText(SUMMARY.tldr);
	await expect(card).toContainText("Text changed since this summary");
	// The model and Change model show only once Show the model is chosen
	// in Settings > AI models.
	await expect(card).not.toContainText("gpt-5-mini");
	await expect(card.getByRole("link", { name: "Change model" })).toHaveCount(0);
	await expectAccessibleInBothSchemes(page, { screenshot: "summary-flags" });
	await card.getByRole("button", { name: "Regenerate in French" }).click();
	// The button goes as the summary is written again: its tab keeps the
	// focus.
	await expect(
		reader(page).getByRole("tab", { name: "Article" }),
	).toBeFocused();
	await expect(card.locator('[lang="fr"]')).toContainText(SUMMARY.tldr);
	await expect(card).not.toContainText("Text changed since this summary");
	await expect(
		card.getByRole("button", { name: "Regenerate in French" }),
	).toHaveCount(0);
	expect(asked()).toBe(1);
});

test("a summary at another detail level offers Regenerate at the current one", async ({
	page,
}) => {
	const { asked } = await serve(
		page,
		{
			...ITEM,
			summary: { ...SUMMARY, detail: "medium", other_detail: true },
		},
		[{ body: stream() }],
	);
	await page.goto("/item/1");
	const card = reader(page).getByRole("tabpanel", { name: "Article" });
	const regenerate = card.getByRole("button", { name: "Regenerate as Short" });
	await expect(regenerate).toBeVisible();
	await expectAccessibleInBothSchemes(page, { screenshot: "summary-detail" });
	await regenerate.click();
	await expect(card.locator('[lang="fr"]')).toContainText(SUMMARY.tldr);
	await expect(regenerate).toHaveCount(0);
	expect(asked()).toBe(1);
});

test("Copy as Markdown puts the summary before the text", async ({
	page,
	context,
}) => {
	await context.grantPermissions(["clipboard-read", "clipboard-write"]);
	await serve(page, { ...ITEM, summary: SUMMARY }, [{ body: stream() }]);
	await page.goto("/item/1");
	await reader(page).getByRole("button", { name: "More actions" }).click();
	await page.getByRole("menuitem", { name: "Copy as Markdown" }).click();
	await expect(page.getByRole("alertdialog")).toContainText(
		"Copied as Markdown",
	);
	expect(await page.evaluate(() => navigator.clipboard.readText())).toContain(
		`## Article summary\n\n${SUMMARY.tldr}\n\n- Un nouveau pilote\n- Moins d'énergie en veille\n\nLe noyau consomme`,
	);
});

test("a summary being written says so, and says when the model is slow", async ({
	page,
}) => {
	await page.clock.install();
	let answer = () => {};
	const after = new Promise<void>((resolve) => {
		answer = resolve;
	});
	await serve(page, ITEM, [{ body: stream(), after }]);
	await page.goto("/item/1");
	await expect(reader(page).getByText(/consomme moins/)).toBeVisible();
	await summarize(page).click();
	const card = reader(page).getByRole("tabpanel", { name: "Article" });
	const progress = card.getByRole("status");
	await expect(progress).toHaveText("Writing the summary…");
	await page.clock.fastForward(21_000);
	await expect(progress).toContainText("The model is taking a while");
	await card.screenshot({
		path: test.info().outputPath("summary-writing.png"),
	});
	answer();
	await expect(card.getByText(SUMMARY.tldr)).toBeVisible();
	await expect(progress).toBeEmpty();
});

test("a big article asks first, with its size, then runs or is left", async ({
	page,
}) => {
	const confirm = `event: confirm\ndata: ${JSON.stringify({ tokens: 120000, cost: 0.12 })}\n\n`;
	const { asked, bodies } = await serve(page, ITEM, [
		{ body: confirm },
		{ body: stream({ ...SUMMARY, tokens: 120000, cost: 0.118 }) },
		{ body: confirm },
	]);
	await page.goto("/item/1");
	await summarize(page).click();
	const card = reader(page).getByRole("tabpanel", { name: "Article" });
	await expect(
		card.getByText(
			"This article makes a long prompt: an estimated 120,000 tokens, $0.12. Summarize it?",
		),
	).toBeVisible();
	await expectAccessibleInBothSchemes(page, { screenshot: "summary-asks" });
	await card.getByRole("button", { name: "Summarize" }).click();
	await expect(card.getByRole("listitem")).toHaveText(SUMMARY.points);
	await expect(card.getByText("Used 120,000 tokens, $0.12")).toBeVisible();
	expect(bodies).toEqual([null, { confirmed: true }]);
	// Asked again, Not now leaves the stored summary as it was.
	await reader(page)
		.getByRole("region", { name: "Summaries" })
		.getByRole("button", { name: "Regenerate summary" })
		.click();
	await card.getByRole("button", { name: "Not now" }).click();
	await expect(card.getByText(/This article is long/)).toHaveCount(0);
	await expect(card.getByRole("listitem")).toHaveText(SUMMARY.points);
	expect(asked()).toBe(3);
});

test("a summary stored before its connection was lost shows, with no Retry", async ({
	page,
}) => {
	const item = { ...ITEM };
	await serve(page, item, [{ body: stream() }]);
	let asked = 0;
	// Cut before its end: nothing is stored, then only the end was lost.
	await page.route("/api/items/1/summary", (route) => {
		asked += 1;
		if (asked === 2) item.summary = SUMMARY;
		return route.abort();
	});
	await page.goto("/item/1");
	const article = page.getByRole("region", { name: "Article", exact: true });
	await article.getByRole("button", { name: "Summarize" }).first().click();
	const failure = article.getByRole("alert");
	await expect(failure).toContainText("Feedora can't be reached.");
	await page.waitForTimeout(300);
	await article.getByRole("button", { name: "Retry" }).click();
	await expect(article.getByText(SUMMARY.tldr)).toBeVisible();
	await expect(failure).toHaveCount(0);
	await expect(article.getByRole("button", { name: "Retry" })).toHaveCount(0);
	expect(asked).toBe(2);
});
