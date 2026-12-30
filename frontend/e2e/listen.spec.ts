// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Locator, type Page, test } from "@playwright/test";
import type {
	ArticleSummary,
	Digest,
	Item,
	ItemRow,
} from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { mediaTitle, pressMedia, recordMediaSession } from "./mediaSession";
import { serveMp3 } from "./mp3";
import { spoken, stubSpeech } from "./speech";
import { DEFAULT_SETTINGS, serveStatus } from "./status";

const DIGEST: Digest = {
	id: 5,
	scope: { view: "source", id: 1, name: "Le Monde" },
	lang: "fr",
	model: "gpt-5-mini",
	created_at: "2026-11-20T08:00:00Z",
	articles: 2,
	text: [
		"Une journée dominée par la politique.",
		"## Économie",
		"| Indice | Clôture |\n| --- | --- |\n| CAC 40 | +1,2 % |",
		"La Bourse a fini en hausse.",
	].join("\n\n"),
	items: [],
	themes: [],
	deep: false,
	stories: [],
	audio_seconds: null,
	unread: 0,
	episodes: [
		{
			number: 1,
			kind: "whole",
			theme: null,
			status: "ready",
			progress: null,
			error: null,
			script: "Bonjour.",
			file: true,
			seconds: 40,
			created_at: "2026-11-20T09:00:00Z",
		},
	],
};

async function serve(page: Page) {
	await serveStatus(page, { time_zone: "Europe/Paris", topic_suggestions: 0 });
	await page.route("/api/digests/5", (route) =>
		route.fulfill({ json: DIGEST }),
	);
	await page.route("/api/digests/5/episodes/1/audio", serveMp3);
}

/** Listen's paragraph in the player bar: "Paragraph N of M". */
const paragraph = (player: Locator) => player.getByText(/^Paragraph \d+ of/);

/** The digest's text, rendered (not the plain text shown before). */
async function openDigest(page: Page) {
	await page.goto("/digests/5");
	await expect(page.getByRole("heading", { name: "Économie" })).toBeVisible();
}

test("Listen reads a digest paragraph by paragraph, with a note for a table", async ({
	page,
}) => {
	await stubSpeech(page);
	await serve(page);
	await openDigest(page);
	const listen = page.getByRole("button", { name: "Listen" });
	await listen.click();

	const player = page.getByRole("region", { name: "Player" });
	await expect(player.getByRole("link")).toHaveText("Le Monde");
	await expect(paragraph(player)).toHaveText("Paragraph 1 of 4");
	await expect(player.getByRole("button", { name: "Pause" })).toBeVisible();
	const first = page.getByText("Une journée dominée par la politique.");
	await expect(first).toHaveAttribute("data-listening");
	expect(await page.evaluate(() => window.spoken[0])).toEqual({
		text: "Une journée dominée par la politique.",
		lang: "fr",
		rate: 1,
	});
	await expectAccessibleInBothSchemes(page, { screenshot: "listen" });

	// Each paragraph follows the last; the table is a note.
	await page.evaluate(() => window.finish());
	await expect(paragraph(player)).toHaveText("Paragraph 2 of 4");
	await expect(first).not.toHaveAttribute("data-listening");
	await expect(page.getByRole("heading", { name: "Économie" })).toHaveAttribute(
		"data-listening",
	);
	await player.getByRole("button", { name: "Next paragraph" }).click();
	await expect(paragraph(player)).toHaveText("Paragraph 3 of 4");
	await player.getByRole("button", { name: "Next paragraph" }).click();
	await player.getByRole("button", { name: "Previous paragraph" }).click();
	await expect(paragraph(player)).toHaveText("Paragraph 3 of 4");
	expect(await spoken(page)).toEqual([
		"Une journée dominée par la politique.",
		"Économie",
		"Table skipped.",
		"La Bourse a fini en hausse.",
		"Table skipped.",
	]);

	// Paused, it reads the paragraph again from its start.
	await player.getByRole("button", { name: "Pause" }).click();
	expect(await page.evaluate(() => window.speaking)).toBe(false);
	await player.getByRole("button", { name: "Play", exact: true }).click();
	expect((await spoken(page)).at(-1)).toBe("Table skipped.");

	// The player's one speed is kept on the device and applies once the
	// slider stops: a drag reads the part again once, not at each step.
	await player.getByRole("button", { name: "Speed: 1×" }).click();
	const before = (await spoken(page)).length;
	const slider = page
		.getByRole("dialog", { name: "Speed" })
		.getByRole("slider", { name: "Speed" });
	for (const step of ["1.1", "1.2", "1.3"]) await slider.fill(step);
	await expect
		.poll(() => page.evaluate(() => window.spoken.at(-1)?.rate))
		.toBe(1.3);
	expect(await spoken(page)).toHaveLength(before + 1);
	await page.keyboard.press("Escape");
	expect(
		await page.evaluate(() => localStorage.getItem("feedora.player.rate")),
	).toBe("1.3");

	// To the end: back to the start, paused, nothing highlighted.
	await player.getByRole("button", { name: "Next paragraph" }).click();
	await page.evaluate(() => window.finish());
	await expect(paragraph(player)).toHaveText("Paragraph 1 of 4");
	await expect(
		player.getByRole("button", { name: "Play", exact: true }),
	).toBeVisible();
	await expect(page.locator("[data-listening]")).toHaveCount(0);

	await player.getByRole("button", { name: "Play", exact: true }).click();
	await player.getByRole("button", { name: "Close the player" }).click();
	await expect(player).toHaveCount(0);
	expect(await page.evaluate(() => window.speaking)).toBe(false);
	await expect(page.locator("[data-listening]")).toHaveCount(0);
	await expect(listen).toBeFocused();
});

test("the lock screen plays, pauses and steps through Listen's paragraphs", async ({
	page,
}) => {
	await recordMediaSession(page);
	await stubSpeech(page);
	await serve(page);
	await openDigest(page);
	await page.getByRole("button", { name: "Listen" }).click();
	const player = page.getByRole("region", { name: "Player" });
	await expect(player.getByRole("button", { name: "Pause" })).toBeVisible();
	expect(await mediaTitle(page)).toBe("Le Monde");

	await pressMedia(page, "nexttrack");
	await expect(page.getByRole("heading", { name: "Économie" })).toHaveAttribute(
		"data-listening",
	);
	await pressMedia(page, "previoustrack");
	await expect(
		page.getByText("Une journée dominée par la politique."),
	).toHaveAttribute("data-listening");
	await pressMedia(page, "pause");
	await expect(
		player.getByRole("button", { name: "Play", exact: true }),
	).toBeVisible();
	await pressMedia(page, "play");
	await expect(player.getByRole("button", { name: "Pause" })).toBeVisible();

	await player.getByRole("button", { name: "Close the player" }).click();
	expect(await mediaTitle(page)).toBeNull();
});

test("Listen picks up the paragraph it was on when the app is on screen again", async ({
	page,
}) => {
	await stubSpeech(page);
	await serve(page);
	await openDigest(page);
	await page.getByRole("button", { name: "Listen" }).click();
	const player = page.getByRole("region", { name: "Player" });
	await expect.poll(() => spoken(page)).toHaveLength(1);
	await page.evaluate(() => window.finish());
	await expect(paragraph(player)).toHaveText("Paragraph 2 of 4");

	// Off screen, the browser stops the voice; back, it reads that
	// paragraph again.
	await page.evaluate(() => {
		window.stopAll();
		document.dispatchEvent(new Event("visibilitychange"));
	});
	await expect.poll(() => page.evaluate(() => window.speaking)).toBe(true);
	expect(await spoken(page)).toEqual([
		"Une journée dominée par la politique.",
		"Économie",
		"Économie",
	]);
	await expect(paragraph(player)).toHaveText("Paragraph 2 of 4");

	// Paused, it stays paused.
	await player.getByRole("button", { name: "Pause" }).click();
	await page.evaluate(() =>
		document.dispatchEvent(new Event("visibilitychange")),
	);
	expect(await page.evaluate(() => window.speaking)).toBe(false);
	await expect(
		player.getByRole("button", { name: "Play", exact: true }),
	).toBeVisible();
});

test("Listen goes past a part its voice fails on, and stops where none works", async ({
	page,
}) => {
	await stubSpeech(page);
	await serve(page);
	await openDigest(page);
	await page.getByRole("button", { name: "Listen" }).click();
	const player = page.getByRole("region", { name: "Player" });
	const problem = player.getByText("Couldn't play it.");
	await expect.poll(() => spoken(page)).toHaveLength(1);
	// One part, then the voice works again.
	await page.evaluate(() => window.fail());
	await page.evaluate(() => window.finish());
	await expect(paragraph(player)).toHaveText("Paragraph 3 of 4");
	await expect(problem).toHaveCount(0);

	// From the start, on every part: it stops where that began.
	await player.getByRole("button", { name: "Previous paragraph" }).click();
	const before = (await spoken(page)).length;
	for (let i = 0; i < 3; i++) await page.evaluate(() => window.fail());
	await expect(problem).toBeVisible();
	await expect(paragraph(player)).toHaveText("Paragraph 2 of 4");
	expect(await spoken(page)).toHaveLength(before + 2);

	// Play tries again.
	await player.getByRole("button", { name: "Play", exact: true }).click();
	await expect(problem).toHaveCount(0);
	expect((await spoken(page)).at(-1)).toBe("Économie");
	expect(await page.evaluate(() => window.speaking)).toBe(true);
});

test("a click on a paragraph reads from it, unless a second press follows", async ({
	page,
}) => {
	await stubSpeech(page);
	await serve(page);
	await openDigest(page);
	await page.getByRole("button", { name: "Listen" }).click();
	const player = page.getByRole("region", { name: "Player" });
	await expect(paragraph(player)).toHaveText("Paragraph 1 of 4");
	// A count, not a slider: Listen moves by paragraphs.
	await expect(player.getByRole("slider")).toHaveCount(0);

	// Clicked while reading: read from there.
	const last = page.getByText("La Bourse a fini en hausse.");
	await last.click();
	await expect(paragraph(player)).toHaveText("Paragraph 4 of 4");
	await expect(last).toHaveAttribute("data-listening");
	await expect
		.poll(async () => (await spoken(page)).at(-1))
		.toBe("La Bourse a fini en hausse.");

	// A double-click, as a double-tap, doesn't jump.
	await player.getByRole("button", { name: "Pause" }).click();
	const before = (await spoken(page)).length;
	await page.getByRole("heading", { name: "Économie" }).dblclick();
	await page.waitForTimeout(400);
	expect(await spoken(page)).toHaveLength(before);
	await expect(paragraph(player)).toHaveText("Paragraph 4 of 4");

	// Nor where the browser selects no word, as Safari may.
	await page.evaluate(() => getSelection()?.removeAllRanges());
	await page.getByRole("heading", { name: "Économie" }).evaluate((heading) => {
		for (const detail of [1, 2]) {
			heading.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true }));
			heading.dispatchEvent(new MouseEvent("click", { bubbles: true, detail }));
		}
	});
	await page.waitForTimeout(400);
	expect(await spoken(page)).toHaveLength(before);

	// A click that clears a selection doesn't jump either.
	await page.evaluate(() => {
		const range = document.createRange();
		const text = [...document.querySelectorAll("p")].find((p) =>
			p.textContent?.startsWith("Une journée"),
		);
		if (text) range.selectNodeContents(text);
		getSelection()?.removeAllRanges();
		getSelection()?.addRange(range);
	});
	await last.click();
	await page.waitForTimeout(400);
	expect(await spoken(page)).toHaveLength(before);

	// Clicked while paused: it plays from there.
	await page.evaluate(() => getSelection()?.removeAllRanges());
	await page.getByRole("heading", { name: "Économie" }).click();
	await expect(paragraph(player)).toHaveText("Paragraph 2 of 4");
	await expect(player.getByRole("button", { name: "Pause" })).toBeVisible();
	expect((await spoken(page)).at(-1)).toBe("Économie");
});

/** The scroll position of the pane that scrolls `locator`; set to `top`
    first, if given. */
function paneScroll(locator: Locator, top?: number) {
	return locator.evaluate((element, top) => {
		let pane = element.parentElement;
		while (pane && !/auto|scroll/.test(getComputedStyle(pane).overflowY))
			pane = pane.parentElement;
		const scroller = pane ?? document.documentElement;
		if (top !== undefined) scroller.scrollTop = top;
		return scroller.scrollTop;
	}, top);
}

test("Listen scrolls the paragraph it reads into view while it is followed", async ({
	page,
}) => {
	await page.emulateMedia({ reducedMotion: "reduce" });
	await stubSpeech(page);
	await serveStatus(page, { time_zone: "Europe/Paris", topic_suggestions: 0 });
	// Paragraphs enough to run well past a screen, each read in one part.
	const long = {
		...DIGEST,
		text: Array.from(
			{ length: 30 },
			(_, at) => `Paragraphe ${at + 1}. ${"Une phrase de plus. ".repeat(9)}`,
		).join("\n\n"),
	};
	await page.route("/api/digests/5", (route) => route.fulfill({ json: long }));
	await page.goto("/digests/5");
	const text = (n: number) => page.getByText(`Paragraphe ${n}.`);
	await expect(text(1)).toBeVisible();
	await page.getByRole("button", { name: "Listen" }).click();
	const player = page.getByRole("region", { name: "Player" });
	await expect(paragraph(player)).toHaveText("Paragraph 1 of 30");

	// Reading on, the text follows: each paragraph comes into view.
	for (let n = 2; n <= 12; n++) {
		await page.evaluate(() => window.finish());
		await expect(text(n)).toHaveAttribute("data-listening");
		await expect(text(n)).toBeInViewport({ ratio: 1 });
	}
	expect(await paneScroll(text(1))).toBeGreaterThan(0);

	// Scrolled away to read elsewhere: left there as it reads on.
	await paneScroll(text(1), 0);
	await page.evaluate(() => window.finish());
	await expect(text(13)).toHaveAttribute("data-listening");
	expect(await paneScroll(text(1))).toBe(0);
	await expect(text(13)).not.toBeInViewport();

	// A paragraph button brings it back.
	await player.getByRole("button", { name: "Next paragraph" }).click();
	await expect(text(14)).toHaveAttribute("data-listening");
	await expect(text(14)).toBeInViewport({ ratio: 1 });
});

test("Listen and an audio digest replace each other", async ({ page }) => {
	await stubSpeech(page);
	await serve(page);
	await openDigest(page);
	const player = page.getByRole("region", { name: "Player" });
	await page
		.getByRole("region", { name: "Audio digest" })
		.getByRole("button", { name: /^Play / })
		.click();
	await expect(player.getByRole("slider", { name: "Position" })).toBeVisible();

	await page.getByRole("button", { name: "Listen" }).click();
	await expect(paragraph(player)).toHaveText("Paragraph 1 of 4");
	expect(await page.evaluate(() => window.speaking)).toBe(true);

	await page
		.getByRole("region", { name: "Audio digest" })
		.getByRole("button", { name: /^Play / })
		.click();
	await expect(player.getByRole("slider", { name: "Position" })).toBeVisible();
	expect(await page.evaluate(() => window.speaking)).toBe(false);
	await expect(page.locator("[data-listening]")).toHaveCount(0);
});

test("Listen reads with the voice and speed chosen for the text's language", async ({
	page,
}) => {
	await stubSpeech(page, {
		voices: [
			{ name: "Thomas", lang: "fr-FR" },
			{ name: "Samantha", lang: "en-US" },
		],
	});
	await page.addInitScript(() => {
		localStorage.setItem(
			"feedora.listen.voices",
			JSON.stringify({ fr: "stub:Thomas" }),
		);
		localStorage.setItem("feedora.player.rate", "1.2");
	});
	await serve(page);
	await openDigest(page);
	await page.getByRole("button", { name: "Listen", exact: true }).click();
	await expect(
		paragraph(page.getByRole("region", { name: "Player" })),
	).toHaveText(/^Paragraph 1 of/);
	expect(await page.evaluate(() => window.spoken[0])).toMatchObject({
		lang: "fr",
		rate: 1.2,
		voice: "Thomas",
	});
});

test("without speech in the browser, a digest has no Listen, as an article", async ({
	page,
}) => {
	await page.addInitScript(() => {
		// biome-ignore lint/suspicious/noExplicitAny: removing a browser API
		delete (window as any).speechSynthesis;
	});
	await serve(page);
	await openDigest(page);
	await expect(
		page.getByRole("button", { name: "More actions" }),
	).toBeVisible();
	await expect(page.getByRole("button", { name: "Listen" })).toHaveCount(0);
});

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
	text: "Le noyau consomme moins d'énergie en veille.\n\nUn nouveau pilote arrive aussi.",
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
	summary: SUMMARY,
	has_discussion: false,
	discussion_summary: null,
	translations: [],
	story: [],
	topics: [],
	highlights: [],
};

async function serveArticle(page: Page, item: Item = ITEM) {
	const row: ItemRow = {
		id: ITEM.id,
		title: ITEM.title,
		url: ITEM.url,
		sources: [{ id: 1, title: "Le Monde" }],
		published_at: null,
		first_seen_at: new Date().toISOString(),
		listed_at: new Date().toISOString(),
		read: true,
		starred: false,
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
	await page.route("/api/items/1", (route) => route.fulfill({ json: item }));
	await page.goto("/item/1");
	await expect(page.getByRole("heading", { name: item.title })).toBeVisible();
}

test("the reader's Listen and l read the article's title, then its text", async ({
	page,
}) => {
	await stubSpeech(page);
	await serveArticle(page);
	await page
		.getByRole("toolbar", { name: "Article actions" })
		.getByRole("button", { name: "Listen" })
		.first()
		.click();
	const player = page.getByRole("region", { name: "Player" });
	await expect(player.getByRole("link")).toHaveText(ITEM.title);
	await expect(paragraph(player)).toHaveText("Paragraph 1 of 3");
	await expect(page.getByRole("heading", { name: ITEM.title })).toHaveAttribute(
		"data-listening",
	);
	expect(await spoken(page)).toEqual([ITEM.title]);
	await page.evaluate(() => window.finish());
	await expect(paragraph(player)).toHaveText("Paragraph 2 of 3");
	await expect(
		page.getByText("Le noyau consomme moins d'énergie en veille."),
	).toHaveAttribute("data-listening");
	expect(await spoken(page)).toEqual([
		ITEM.title,
		"Le noyau consomme moins d'énergie en veille.",
	]);
	await expectAccessibleInBothSchemes(page, { screenshot: "listen-reader" });
	await player.getByRole("button", { name: "Close the player" }).click();

	await page.keyboard.press("l");
	await expect(paragraph(player)).toHaveText("Paragraph 1 of 3");
	expect((await spoken(page)).at(-1)).toBe(ITEM.title);
});

test("the reader's Listen follows a table in the article's pane", async ({
	page,
}) => {
	await page.emulateMedia({ reducedMotion: "reduce" });
	await stubSpeech(page);
	// A table, which scrolls sideways in a box of its own, past a screen.
	const text = (n: number) => page.getByText(`Paragraphe ${n}.`);
	await serveArticle(page, {
		...ITEM,
		text: [
			...Array.from(
				{ length: 14 },
				(_, at) => `Paragraphe ${at + 1}. ${"Une phrase de plus. ".repeat(9)}`,
			),
			"| Indice | Clôture |\n| --- | --- |\n| CAC 40 | +1,2 % |",
			`Paragraphe 15. ${"Une phrase de plus. ".repeat(9)}`,
		].join("\n\n"),
	});
	await page.keyboard.press("l");
	const player = page.getByRole("region", { name: "Player" });
	await expect(paragraph(player)).toHaveText("Paragraph 1 of 17");
	const next = player.getByRole("button", { name: "Next paragraph" });
	for (let n = 2; n <= 16; n++) await next.click();
	const table = page.getByRole("table");
	await expect(table).toHaveAttribute("data-listening");
	await expect(table).toBeInViewport({ ratio: 1 });

	// Scrolled away from, it is left there as it reads on.
	await paneScroll(text(1), 0);
	await page.evaluate(() => window.finish());
	await expect(text(15)).toHaveAttribute("data-listening");
	expect(await paneScroll(text(1))).toBe(0);
});

test("the summary card's Listen reads only the summary", async ({ page }) => {
	await stubSpeech(page);
	await serveArticle(page);
	const card = page.getByRole("region", { name: "Summaries" });
	await card.getByRole("button", { name: "Listen to the summary" }).click();
	const player = page.getByRole("region", { name: "Player" });
	await expect(paragraph(player)).toHaveText("Paragraph 1 of 3");
	await page.evaluate(() => window.finish());
	await page.evaluate(() => window.finish());
	await expect(paragraph(player)).toHaveText("Paragraph 3 of 3");
	await page.evaluate(() => window.finish());
	await expect(
		player.getByRole("button", { name: "Play", exact: true }),
	).toBeVisible();
	expect(await spoken(page)).toEqual([SUMMARY.tldr, ...SUMMARY.points]);
});

test("a summary written again stops its Listen, which waits for it in place", async ({
	page,
}) => {
	await stubSpeech(page);
	let release = () => {};
	const held = new Promise<void>((resolve) => {
		release = resolve;
	});
	await serveArticle(page);
	// After the routes serveArticle sets, which would answer first.
	await page.route("/api/items/1/summary", async (route) => {
		await held;
		const done = { tokens_in: 1, tokens_out: 1, cost: null, summary: SUMMARY };
		await route.fulfill({
			contentType: "text/event-stream",
			body: `event: done\ndata: ${JSON.stringify(done)}\n\n`,
		});
	});
	const card = page.getByRole("region", { name: "Summaries" });
	const listen = card.getByRole("button", { name: "Listen to the summary" });
	await listen.click();
	const player = page.getByRole("region", { name: "Player" });
	await expect(paragraph(player)).toHaveText("Paragraph 1 of 3");

	await card.getByRole("button", { name: "Regenerate summary" }).click();
	await expect(player).toHaveCount(0);
	await expect(listen).toBeDisabled();
	release();
	await expect(listen).toBeEnabled();
});

test("the phone's bottom bar fits a 360px screen with Listen", async ({
	page,
	isMobile,
}) => {
	test.skip(!isMobile, "The bottom bar is the phone's");
	await page.setViewportSize({ width: 360, height: 740 });
	await stubSpeech(page);
	await serveArticle(page);
	const buttons = page
		.getByRole("toolbar", { name: "Article actions" })
		.getByRole("button");
	await expect(buttons).toHaveCount(8);
	for (const button of await buttons.all()) {
		const box = await button.boundingBox();
		expect(box?.x).toBeGreaterThanOrEqual(0);
		expect((box?.x ?? 0) + (box?.width ?? 0)).toBeLessThanOrEqual(360);
	}
});

for (const language of ["en", "ar"]) {
	test(`a touch screen under 352 px keeps every action, some in ⋯ (${language})`, async ({
		page,
		isMobile,
	}) => {
		test.skip(!isMobile, "a touch screen");
		await stubSpeech(page);
		await serveArticle(page);
		await page.route("/api/settings", (route) =>
			route.fulfill({
				json: { ...DEFAULT_SETTINGS, interface_language: language },
			}),
		);
		const bars = page.locator("main").getByRole("toolbar");
		const bottom = bars.last().getByRole("button");
		for (const [width, count] of [
			[320, 5],
			[351, 5],
			[352, 8],
		] as const) {
			await page.setViewportSize({ width, height: 568 });
			await page.goto("/item/1");
			await expect(page.locator("html")).toHaveAttribute("lang", language);
			await expect(bottom).toHaveCount(count);
			for (const button of await bottom.all()) {
				const box = await button.boundingBox();
				expect(box?.x).toBeGreaterThanOrEqual(0);
				expect(box?.width).toBe(44);
				expect((box?.x ?? 0) + 44).toBeLessThanOrEqual(width);
			}
		}
		if (language !== "en") return;
		// Turned or resized with the article open.
		await page.setViewportSize({ width: 320, height: 568 });
		await expect(bottom).toHaveCount(5);
		await page.getByRole("button", { name: "More actions" }).click();
		for (const name of ["Regenerate summary", "Chat", "Open original"])
			await expect(page.getByRole("menuitem", { name })).toBeVisible();
		await page.getByRole("menuitem", { name: "Listen" }).click();
		await expect(page.getByRole("region", { name: "Player" })).toBeVisible();
	});
}
