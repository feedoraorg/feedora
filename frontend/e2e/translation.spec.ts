// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import type { ArticleTranslation, Item, ItemRow } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { DEFAULT_SETTINGS, serveStatus } from "./status";

const ITEM: Item = {
	id: 1,
	title: "Der Kernel spart Energie",
	url: "https://feedora.example.com/1",
	author: null,
	published_at: "2026-11-03T09:30:00Z",
	first_seen_at: "2026-11-03T09:45:00Z",
	listed_at: "2026-11-03T09:30:00Z",
	sources: [{ id: 1, title: "Heise", comments_url: null, comments_site: null }],
	text: "Der Kernel verbraucht im Ruhezustand weniger Energie.\n\n```\nsleep()\n```\n\nEin neuer Treiber kommt hinzu.",
	content_from: "page",
	text_removed: false,
	page_blocked: null,
	has_feed_text: false,
	own_text: false,
	media: null,
	lang: "de",
	expected_seconds: 60,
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

const TRANSLATION: ArticleTranslation = {
	lang: "fr",
	title: "Le noyau économise l'énergie",
	text: "Le noyau consomme moins d'énergie en veille.\n\n```\nsleep()\n```\n\nUn nouveau pilote arrive.",
	model: "gpt-5-mini",
	created_at: "2026-12-03T10:00:00Z",
	text_changed: false,
};

/** The stream the server sends: the first batch with its title, the code
    kept, the last batch, then `done`. */
function stream(translation = TRANSLATION): string {
	const events: [string, unknown][] = [
		["delta", { text: `# ${translation.title}\n\nLe noyau consomme` }],
		[
			"part",
			{
				index: 0,
				text: "Le noyau consomme moins d'énergie en veille.",
				title: translation.title,
			},
		],
		["part", { index: 1, text: "\n```\nsleep()\n```\n" }],
		["delta", { text: "Un nouveau pilote arrive." }],
		["part", { index: 2, text: "Un nouveau pilote arrive." }],
		["done", { tokens_in: 100, tokens_out: 40, cost: null, translation }],
	];
	return events
		.map(([name, data]) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`)
		.join("");
}

/** Serves the article and answers the translation requests with `answers`
    in turn, the last one again after, recording the requests' bodies. A Text
    generation model is set up. */
function serve(page: Page, item: Item, ...answers: string[]) {
	return serveWith(true, page, item, answers);
}

async function serveWith(
	hasModel: boolean,
	page: Page,
	item: Item,
	answers: string[],
) {
	const row: ItemRow = {
		id: item.id,
		title: item.title,
		url: item.url,
		sources: [{ id: 1, title: "Heise" }],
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
	const bodies: unknown[] = [];
	await page.route(`/api/items/${item.id}/translation`, (route) => {
		bodies.push(route.request().postDataJSON());
		const body = answers[Math.min(bodies.length, answers.length) - 1];
		return route.fulfill({ contentType: "text/event-stream", body });
	});
	return bodies;
}

/** The reader's status line, which screen readers announce. */
function status(page: Page) {
	return page.locator('[data-pane="reader"] > [role="status"]');
}

function reader(page: Page) {
	return page.getByRole("region", { name: "Article", exact: true });
}

async function menu(page: Page, item: string) {
	await reader(page).getByRole("button", { name: "More actions" }).click();
	await page.getByRole("menuitem", { name: item }).click();
}

test("Translate replaces the article with its translation, and Show original brings it back", async ({
	page,
}) => {
	const bodies = await serve(page, ITEM, stream());
	await page.goto("/item/1");
	const article = reader(page);
	await expect(article.getByText(/weniger Energie/)).toBeVisible();

	await menu(page, "Translate to French");
	const title = article.getByRole("heading", { level: 2 });
	await expect(title).toHaveText(TRANSLATION.title);
	await expect(title).toHaveAttribute("lang", "fr");
	await expect(article.getByText("Un nouveau pilote arrive.")).toBeVisible();
	await expect(article.getByText("sleep()")).toBeVisible();
	await expect(article.getByText(/weniger Energie/)).toHaveCount(0);
	await expect(
		article.getByRole("article").getByText(/Translated from German/),
	).toBeVisible();
	// The AI output language: the server takes it when none is named.
	expect(bodies).toEqual([{}]);
	await expectAccessibleInBothSchemes(page, { screenshot: "translated" });

	await article.getByRole("button", { name: "Show original" }).click();
	await expect(title).toHaveText(ITEM.title);
	await expect(article.getByText(/weniger Energie/)).toBeVisible();
	await menu(page, "Show translation");
	await expect(title).toHaveText(TRANSLATION.title);
});

test("an article with a translation opens on it, and a changed text offers Translate again", async ({
	page,
}) => {
	const bodies = await serve(
		page,
		{ ...ITEM, translations: [{ ...TRANSLATION, text_changed: true }] },
		stream(),
	);
	await page.goto("/item/1");
	const article = reader(page);
	await expect(article.getByRole("heading", { level: 2 })).toHaveText(
		TRANSLATION.title,
	);
	await expect(
		article.getByText(/Text changed since this translation/),
	).toBeVisible();
	await article.getByRole("button", { name: "Translate again" }).click();
	await expect(
		article.getByText(/Text changed since this translation/),
	).toHaveCount(0);
	expect(bodies).toEqual([{ language: { tag: "fr", name: "French" } }]);
});

test("Translate to… translates into the language picked, remembered on the device", async ({
	page,
}) => {
	const spanish = { ...TRANSLATION, lang: "es", title: "El núcleo ahorra" };
	const bodies = await serve(page, ITEM, stream(spanish));
	await page.goto("/item/1");
	await menu(page, "Translate to…");
	const dialog = page.getByRole("dialog", { name: "Translate to…" });
	await dialog.getByRole("button", { name: /Language/ }).click();
	await page.getByRole("option", { name: "Spanish" }).click();
	await dialog.getByRole("button", { name: "Translate" }).click();
	await expect(reader(page).getByRole("heading", { level: 2 })).toHaveText(
		spanish.title,
	);
	expect(bodies).toEqual([{ language: { tag: "es", name: "Spanish" } }]);
	await menu(page, "Translate to…");
	await expect(dialog.getByRole("button", { name: /Language/ })).toContainText(
		"Spanish",
	);
});

test("a translation into Arabic reads right to left as soon as it shows", async ({
	page,
}) => {
	const arabic = {
		...TRANSLATION,
		lang: "ar",
		title: "Mistral",
		text: "Mistral يوفر الطاقة.\n\n```\nsleep()\n```\n\nبرنامج تشغيل جديد.",
	};
	await serve(page, ITEM, stream(arabic));
	await page.goto("/item/1");
	const article = reader(page);
	const title = article.getByRole("heading", { level: 2 });
	// The original finds its direction in its text.
	await expect(title).toHaveAttribute("dir", "auto");
	await menu(page, "Translate to…");
	const dialog = page.getByRole("dialog", { name: "Translate to…" });
	await dialog.getByRole("button", { name: /Language/ }).click();
	await page.getByRole("option", { name: "Arabic" }).click();
	await dialog.getByRole("button", { name: "Translate" }).click();
	// Its title starts with a Latin name: the language sets the direction.
	await expect(title).toHaveText("Mistral");
	await expect(title).toHaveAttribute("dir", "rtl");
	await expect(title).toHaveCSS("direction", "rtl");
	const body = article.locator("[lang=ar]").last();
	await expect(body).toContainText("برنامج تشغيل جديد.");
	await expect(body).toHaveCSS("direction", "rtl");
	await article.getByRole("button", { name: "Show original" }).click();
	await expect(title).toHaveAttribute("dir", "auto");
});

test("Translate to… never starts on the article's own language", async ({
	page,
}) => {
	const french = { ...ITEM, lang: "fr", title: "Le noyau économise" };
	const bodies = await serve(page, french, stream());
	await page.goto("/item/1");
	await menu(page, "Translate to…");
	const dialog = page.getByRole("dialog", { name: "Translate to…" });
	const translate = dialog.getByRole("button", { name: "Translate" });
	await expect(translate).toBeDisabled();
	await dialog.getByRole("button", { name: /Language/ }).click();
	await page.getByRole("option", { name: "French" }).click();
	await expect(dialog).toContainText(
		"The article is already in French: choose another language.",
	);
	await expect(translate).toBeDisabled();
	await dialog.getByRole("button", { name: /Language/ }).click();
	await page.getByRole("option", { name: "German" }).click();
	await expect(translate).toBeEnabled();
	await translate.click();
	await expect
		.poll(() => bodies)
		.toEqual([{ language: { tag: "de", name: "German" } }]);
});

test("Translate to… waits on the article's own language typed as a code", async ({
	page,
}) => {
	const french = { ...ITEM, lang: "fr-CA", title: "Le noyau économise" };
	await serve(page, french);
	await page.goto("/item/1");
	await menu(page, "Translate to…");
	const dialog = page.getByRole("dialog", { name: "Translate to…" });
	await dialog.getByRole("button", { name: /Language/ }).click();
	await page.getByRole("option", { name: "Other language…" }).click();
	await dialog.getByRole("textbox").fill("fr");
	await expect(dialog).toContainText(
		"The article is already in French: choose another language.",
	);
	await expect(
		dialog.getByRole("button", { name: "Translate" }),
	).toBeDisabled();
});

test("Translate to… judges the article's own language, not the translation shown", async ({
	page,
}) => {
	await serve(page, { ...ITEM, translations: [TRANSLATION] });
	await page.goto("/item/1");
	await expect(reader(page).getByRole("heading", { level: 2 })).toHaveText(
		TRANSLATION.title,
	);
	await menu(page, "Translate to…");
	const dialog = page.getByRole("dialog", { name: "Translate to…" });
	await expect(dialog.getByRole("button", { name: /Language/ })).toContainText(
		"French",
	);
	await expect(dialog.getByRole("button", { name: "Translate" })).toBeEnabled();
});

test("a long translation asks first, and runs when confirmed", async ({
	page,
}) => {
	const confirm = `event: confirm\ndata: ${JSON.stringify({ tokens: 62_000, cost: 0.06 })}\n\n`;
	const bodies = await serve(page, ITEM, confirm, confirm, stream());
	await page.goto("/item/1");
	await menu(page, "Translate to French");
	const article = reader(page);
	const question = article.getByText(
		/an estimated 62,000 tokens, \$0\.06\. Translate it\?/,
	);
	await expect(question).toBeVisible();
	await article.getByRole("button", { name: "Not now" }).click();
	await expect(question).toHaveCount(0);
	// The line's buttons go with it: focus moves to the title.
	const title = article.getByRole("heading", { level: 2 });
	await expect(title).toBeFocused();

	await menu(page, "Translate to French");
	await article.getByRole("button", { name: "Translate", exact: true }).click();
	await expect(title).toHaveText(TRANSLATION.title);
	expect(bodies).toEqual([{}, {}, { confirmed: true }]);
});

test("a failed translation keeps the stored one, and Show original moves focus to the title", async ({
	page,
}) => {
	const failed = `event: error\ndata: ${JSON.stringify({ code: "ai_unreachable", detail: "The AI provider can't be reached." })}\n\n`;
	await serve(
		page,
		{ ...ITEM, translations: [{ ...TRANSLATION, text_changed: true }] },
		failed,
	);
	await page.goto("/item/1");
	const article = reader(page);
	const title = article.getByRole("heading", { level: 2 });
	await expect(title).toHaveText(TRANSLATION.title);
	await article.getByRole("button", { name: "Translate again" }).click();
	await expect(article.getByRole("alert")).toBeVisible();
	await expect(title).toHaveText(TRANSLATION.title);

	await menu(page, "Show original");
	await expect(article.getByRole("alert")).toHaveCount(0);
	await expect(title).toHaveText(ITEM.title);
	await menu(page, "Show translation");
	await expect(title).toHaveText(TRANSLATION.title);
	await article.getByRole("button", { name: "Show original" }).click();
	await expect(title).toHaveText(ITEM.title);
	await expect(title).toBeFocused();
});

test("a translation without a Text generation model links to the settings, with no Retry", async ({
	page,
}) => {
	const failed = `event: error\ndata: ${JSON.stringify({ code: "ai_not_configured", detail: "Set up Text generation in Settings first." })}\n\n`;
	// A browser without a translator of its own.
	await page.addInitScript("delete window.Translator");
	await serveWith(false, page, ITEM, [failed]);
	await page.goto("/item/1");
	const article = reader(page);
	await menu(page, "Translate to French");
	const alert = article.getByRole("alert");
	await expect(alert).toContainText(
		"Set up Text generation in Settings first.",
	);
	await expect(
		alert.getByRole("link", { name: "AI providers" }),
	).toHaveAttribute("href", "/settings#providers");
	await expect(alert.getByRole("link", { name: "AI models" })).toBeVisible();
	await expect(alert.getByRole("button", { name: "Retry" })).toHaveCount(0);
});

/** The original's runs, as the server splits the text. */
const RUNS = {
	title: ITEM.title,
	text_hash: "abc",
	runs: [
		{
			text: "Der Kernel verbraucht im Ruhezustand weniger Energie.",
			translated: true,
		},
		{ text: "\n```\nsleep()\n```\n", translated: false },
		{ text: "Ein neuer Treiber kommt hinzu.", translated: true },
	],
};

async function serveRuns(page: Page) {
	await page.route(`/api/items/${ITEM.id}/translation/runs`, (route) =>
		route.fulfill({ json: RUNS }),
	);
}

/** A built-in translator that writes "fr:" before each text, whose model
    downloads until `window.finishDownload()` is called; a text with `held`
    in it waits for `window.release()`. */
async function fakeTranslator(page: Page, held?: string, isChosen = true) {
	await page.addInitScript(
		({ held, isChosen }) => {
			if (isChosen) localStorage.setItem("feedora.translateOnDevice", "1");
			let finish = () => {};
			const downloaded = new Promise<void>((resolve) => {
				finish = resolve;
			});
			let release = () => {};
			const released = new Promise<void>((resolve) => {
				release = resolve;
			});
			Object.assign(window, {
				finishDownload: () => finish(),
				release: () => release(),
				Translator: {
					availability: async () => "downloadable",
					create: async ({
						monitor,
					}: {
						monitor: (m: {
							addEventListener: (
								type: string,
								listener: (event: { loaded: number }) => void,
							) => void;
						}) => void;
					}) => {
						let progress = (_: { loaded: number }) => {};
						monitor({
							addEventListener: (_, listener) => {
								progress = listener;
							},
						});
						progress({ loaded: 0.42 });
						await downloaded;
						progress({ loaded: 1 });
						return {
							inputQuota: 10_000,
							measureInputUsage: async (text: string) => text.length,
							translate: async (text: string) => {
								if (held && text.includes(held)) await released;
								return `fr:${text}`;
							},
							destroy: () => {},
						};
					},
				},
			});
		},
		{ held, isChosen },
	);
}

test("The browser's translator downloads the pair, then the server stores what the device wrote", async ({
	page,
}) => {
	await fakeTranslator(page);
	const bodies = await serve(page, ITEM, stream());
	await serveRuns(page);
	await page.goto("/item/1");
	const article = reader(page);
	await expect(article.getByText(/weniger Energie/)).toBeVisible();

	await menu(page, "Translate to French");
	await expect(
		article.getByText(
			"Downloading the German to French translation model… 42%",
		),
	).toBeVisible();
	await expectAccessibleInBothSchemes(page, { screenshot: "device-download" });
	await page.evaluate(() =>
		(window as unknown as { finishDownload: () => void }).finishDownload(),
	);
	const title = article.getByRole("heading", { level: 2 });
	await expect(title).toHaveText(TRANSLATION.title);
	await expect(
		article.getByRole("article").getByText(/Translating to/),
	).toHaveCount(0);
	expect(bodies).toEqual([
		{
			device: {
				text_hash: "abc",
				title: `fr:${ITEM.title}`,
				runs: [
					"fr:Der Kernel verbraucht im Ruhezustand weniger Energie.",
					null,
					"fr:Ein neuer Treiber kommt hinzu.",
				],
			},
		},
	]);
});

for (const hasModel of [false, true]) {
	test(`with the switch off, ${hasModel ? "the text model translates" : "the browser translates when no text model is set up"}`, async ({
		page,
	}) => {
		await fakeTranslator(page, undefined, false);
		const bodies = await serveWith(hasModel, page, ITEM, [stream()]);
		await serveRuns(page);
		await page.goto("/item/1");
		await expect(reader(page).getByText(/weniger Energie/)).toBeVisible();
		await menu(page, "Translate to French");
		if (!hasModel) {
			await expect(reader(page).getByText(/Downloading/)).toBeVisible();
			await page.evaluate("window.finishDownload()");
		}
		await expect.poll(() => bodies.length).toBe(1);
		expect("device" in (bodies[0] as object)).toBe(!hasModel);
	});
}

test("an article the browser finds in the language asked for is translated only on a second word", async ({
	page,
}) => {
	await fakeTranslator(page);
	await page.addInitScript(() =>
		Object.assign(window, {
			LanguageDetector: {
				availability: async () => "available",
				create: async () => ({
					detect: async () => [{ detectedLanguage: "fr", confidence: 0.99 }],
					destroy: () => {},
				}),
			},
		}),
	);
	const bodies = await serve(page, { ...ITEM, lang: null }, stream());
	await serveRuns(page);
	await page.goto("/item/1");
	const article = reader(page);
	await expect(article.getByText(/weniger Energie/)).toBeVisible();
	await menu(page, "Translate to French");
	const notice = article.getByText(
		"This article seems to be in French already. Translate it anyway?",
	);
	await expect(notice).toBeVisible();
	await expectAccessibleInBothSchemes(page, { screenshot: "translation-own" });
	await article.getByRole("button", { name: "Not now" }).click();
	await expect(notice).toHaveCount(0);
	expect(bodies).toEqual([]);

	await menu(page, "Translate to French");
	await article.getByRole("button", { name: "Translate", exact: true }).click();
	await expect.poll(() => bodies).toEqual([{}]);
	await expect(notice).toHaveCount(0);
});

test("a long rest asks first, and what the device wrote is sent again", async ({
	page,
}) => {
	await fakeTranslator(page);
	const confirm = `event: confirm\ndata: ${JSON.stringify({ tokens: 67_000, cost: 0.067 })}\n\n`;
	const bodies = await serve(page, ITEM, confirm, stream());
	await serveRuns(page);
	await page.goto("/item/1");
	const article = reader(page);
	await menu(page, "Translate to French");
	await expect(article.getByText(/Downloading/)).toBeVisible();
	await page.evaluate("window.finishDownload()");
	await article.getByRole("button", { name: "Translate", exact: true }).click();
	await expect(article.getByRole("heading", { level: 2 })).toHaveText(
		TRANSLATION.title,
	);
	expect(bodies).toHaveLength(2);
	expect(bodies[0]).toHaveProperty("device.runs.0");
	expect(bodies[1]).toEqual({ ...(bodies[0] as object), confirmed: true });
});

test("Stop during the download ends the translation and sends nothing", async ({
	page,
}) => {
	await fakeTranslator(page);
	const bodies = await serve(page, ITEM, stream());
	await page.goto("/item/1");
	const article = reader(page);
	await menu(page, "Translate to French");
	await article.getByRole("button", { name: "Stop" }).click();
	await expect(article.getByText(/Downloading the/)).toHaveCount(0);
	await expect(article.getByText(/weniger Energie/)).toBeVisible();
	expect(bodies).toEqual([]);
});

test("while the device translates, each run takes its place and the rest waits, muted, in its language", async ({
	page,
}) => {
	await page.emulateMedia({ reducedMotion: "no-preference" });
	await fakeTranslator(page, "Treiber");
	await serve(page, ITEM, stream());
	await serveRuns(page);
	await page.goto("/item/1");
	const article = reader(page);
	await expect(article.getByText(/weniger Energie/)).toBeVisible();

	await menu(page, "Translate to French");
	await page.evaluate(() =>
		(window as unknown as { finishDownload: () => void }).finishDownload(),
	);
	const written = article.locator('[lang="fr"]', {
		hasText: "fr:Der Kernel verbraucht im Ruhezustand weniger Energie.",
	});
	await expect(written).toBeVisible();
	const rest = article.locator('[lang="de"]', {
		hasText: "Ein neuer Treiber kommt hinzu.",
	});
	await expect(rest).toBeVisible();
	const color = (locator: typeof rest) =>
		locator.evaluate((element) => getComputedStyle(element).color);
	expect(await color(rest)).not.toBe(await color(written));
	// The run written fades in, unless motion is reduced.
	const fade = () =>
		written.evaluate(
			(element) =>
				getComputedStyle(element.parentElement as Element).animationName,
		);
	expect(await fade()).not.toBe("none");
	await page.emulateMedia({ reducedMotion: "reduce" });
	expect(await fade()).toBe("none");
	await expect(
		article.getByRole("article").getByText(/Translating to French/),
	).toBeVisible();
	await expect(status(page)).toHaveText("Translating to French…");
	await expectAccessibleInBothSchemes(page, { screenshot: "translating" });

	await page.evaluate(() =>
		(window as unknown as { release: () => void }).release(),
	);
	await expect(
		article.getByRole("article").getByText(/Translated from German/),
	).toBeVisible();
	await expect(status(page)).toHaveText("Translated from German");
	await expect(article.getByText(/Ein neuer Treiber/)).toHaveCount(0);
});

test("while the model translates, a pulse shows, and a line says when it is slow", async ({
	page,
}) => {
	await page.clock.install();
	let answer = () => {};
	const after = new Promise<void>((resolve) => {
		answer = resolve;
	});
	await serve(page, ITEM);
	await page.route(`/api/items/${ITEM.id}/translation`, async (route) => {
		await after;
		await route.fulfill({ contentType: "text/event-stream", body: stream() });
	});
	await serveRuns(page);
	await page.goto("/item/1");
	const article = reader(page);
	await expect(article.getByText(/weniger Energie/)).toBeVisible();

	await menu(page, "Translate to French");
	const notice = article
		.getByRole("article")
		.getByText(/Translating to French/);
	await expect(notice).toHaveText("Translating to French…");
	await expect(article.locator("[data-pulse]")).toBeVisible();
	await expect(status(page)).toHaveText("Translating to French…");
	// Nothing written yet: the original stays, muted.
	await expect(article.getByText(/weniger Energie/)).toBeVisible();
	await page.clock.fastForward(21_000);
	await expect(notice).toHaveText(
		"Translating to French… The model is taking a while to answer.",
	);
	answer();
	await expect(
		article.getByRole("article").getByText(/Translated from German/),
	).toBeVisible();
	await expect(article.locator("[data-pulse]")).toHaveCount(0);
});

test("a translation stored before its connection was lost shows, with no Retry", async ({
	page,
}) => {
	const item = { ...ITEM };
	await serve(page, item, stream());
	let asked = 0;
	await page.route("/api/items/1/translation", (route) => {
		asked += 1;
		item.translations = [TRANSLATION];
		return route.abort();
	});
	await page.goto("/item/1");
	const article = reader(page);
	await menu(page, "Translate to French");
	await expect(article.getByRole("heading", { level: 2 })).toHaveText(
		TRANSLATION.title,
	);
	await expect(article.getByRole("alert")).toHaveCount(0);
	await expect(article.getByRole("button", { name: "Retry" })).toHaveCount(0);
	expect(asked).toBe(1);
});
