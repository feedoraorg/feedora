// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Locator, type Page, test } from "@playwright/test";
import type {
	AiUsage,
	ModelSetting,
	ModelSettingChange,
	ModelSettings,
	Provider,
	Settings,
} from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { DEFAULT_SETTINGS, serveStatus } from "./status";

/** Serves the settings from `stored` over the defaults, recording each change. */
/** The Model box of `group`, scrolled into view first and the scroll's events
    let through: Playwright's own scroll right before a click fires a late
    scroll event that closes the list the focus just opened. */
async function modelBox(page: Page, group: Locator, name = "Model") {
	const model = group.getByRole("combobox", { name });
	await model.scrollIntoViewIfNeeded();
	await page.evaluate(
		() =>
			new Promise((resolve) =>
				requestAnimationFrame(() => requestAnimationFrame(resolve)),
			),
	);
	return model;
}

async function open(
	page: Page,
	stored: Partial<Settings> = {},
	{
		failing = false,
		serve,
		language = false,
	}: {
		failing?: boolean;
		serve?: () => Promise<unknown>;
		/** Language and region, where the AI output language is set. */
		language?: boolean;
	} = {},
) {
	let settings: Settings = { ...DEFAULT_SETTINGS, ...stored };
	const changes: Partial<Settings>[] = [];
	await serveStatus(page);
	await page.route("/api/settings", (route) => {
		if (route.request().method() === "PATCH") {
			const change = route.request().postDataJSON();
			changes.push(change);
			if (failing) {
				return route.fulfill({
					status: 500,
					contentType: "application/problem+json",
					json: { code: "internal_error", detail: "Internal error" },
				});
			}
			settings = { ...settings, ...change };
		}
		return route.fulfill({ json: settings });
	});
	// After the status routes, which would answer in their place.
	await serve?.();
	await page.goto(language ? "/settings#appearance" : "/settings#models");
	// In English, or French in a French browser.
	const section = page.getByRole("region", {
		name: language ? /^(Language and region|Langue et région)$/ : /^(AI|IA)$/,
	});
	await expect(section).toContainText(
		language
			? /AI output language|Langue de sortie de l’IA/
			: /What the AI writes|Ce que l’IA écrit/,
	);
	return { changes, section };
}

test("the output language is one of 20, or any code that names a language", async ({
	page,
}) => {
	const { changes, section } = await open(page, {}, { language: true });
	const select = section.getByRole("button", { name: /AI output language/ });
	await expect(select).toContainText("Same as interface");

	await select.click();
	await page.getByRole("option", { name: "French" }).click();
	await expect
		.poll(() => changes)
		.toEqual([{ ai_output_language: { tag: "fr", name: "French" } }]);

	await select.click();
	await page.getByRole("option", { name: "Other language…" }).click();
	const code = section.getByLabel("Language code");
	await expect(code).toBeVisible();
	await code.fill("xx");
	await expect(section.getByText("Unknown language code")).toBeVisible();
	await code.press("Enter");
	await code.fill("pt-br");
	await expect(section.getByText("Portuguese (Brazil)")).toBeVisible();
	await expectAccessibleInBothSchemes(page, { screenshot: "other-language" });
	await code.press("Enter");
	await expect.poll(() => changes.length).toBe(2);
	expect(changes[1]).toEqual({
		ai_output_language: { tag: "pt-BR", name: "Portuguese (Brazil)" },
	});

	await select.click();
	await page.getByRole("option", { name: "Same as interface" }).click();
	await expect
		.poll(() => changes.at(-1))
		.toEqual({
			ai_output_language: "interface",
		});
});

test("the AI section names the output language and links to its setting", async ({
	page,
}) => {
	const { section } = await open(page, {
		ai_output_language: { tag: "fr", name: "French" },
	});
	const writes = section.getByRole("region", { name: "What the AI writes" });
	await expect(writes).toContainText("AI output language");
	await expect(writes).toContainText("French");
	await expect(
		writes.getByRole("button", { name: /AI output language/ }),
	).toHaveCount(0);
	await writes.getByRole("link", { name: "Language and region" }).click();
	await expect(page).toHaveURL("/settings#language");
	await expect(
		page.getByRole("button", { name: /AI output language/ }),
	).toContainText("French");
	// Back returns to the AI section.
	await page.goBack();
	await expect(page).toHaveURL("/settings#models");
});

test("Enter that confirms an input method saves no language code", async ({
	page,
}) => {
	const { changes, section } = await open(page, {}, { language: true });
	await section.getByRole("button", { name: /AI output language/ }).click();
	await page.getByRole("option", { name: "Other language…" }).click();
	const code = section.getByLabel("Language code");
	await code.fill("pt");
	await composingEnter(code);
	await code.fill("pt-br");
	await code.press("Enter");
	await expect.poll(() => changes.length).toBe(1);
	expect(changes[0]).toEqual({
		ai_output_language: { tag: "pt-BR", name: "Portuguese (Brazil)" },
	});
});

test("Automatic summaries a day is 50 by default, and points to the sources", async ({
	page,
}) => {
	const { changes, section } = await open(page);
	const perDay = section.getByRole("button", {
		name: /Automatic summaries a day/,
	});
	await expect(perDay).toContainText("50 a day");
	await expect(section).toContainText(
		"Turn them on for a source in its details:",
	);
	await expect(section.getByRole("link", { name: "Sources" })).toHaveAttribute(
		"href",
		"/sources",
	);
	await perDay.click();
	// Turned on per source: no Off here.
	await expect(page.getByRole("option")).toHaveText([
		"5 a day",
		"10 a day",
		"25 a day",
		"50 a day",
		"100 a day",
		"No daily limit",
	]);
	await page.getByRole("option", { name: "10 a day", exact: true }).click();
	await expect(perDay).toContainText("10 a day");
	await expect
		.poll(() => changes)
		.toEqual([{ automatic_summaries_per_day: 10 }]);
	await expectAccessibleInBothSchemes(page, { screenshot: "auto-summaries" });
});

test("Summary detail is Short by default, and Medium or Long can be picked", async ({
	page,
}) => {
	const { changes, section } = await open(page);
	const detail = section.getByRole("button", { name: /Summary detail/ });
	await expect(detail).toContainText("Short");
	await expect(section).toContainText("existing summaries stay as they are.");
	await detail.click();
	await expect(page.getByRole("option")).toHaveText([
		"Short",
		"Medium",
		"Long",
	]);
	await page.getByRole("option", { name: "Long", exact: true }).click();
	await expect(detail).toContainText("Long");
	await expect.poll(() => changes).toEqual([{ summary_detail: "long" }]);
	await expectAccessibleInBothSchemes(page, { screenshot: "summary-detail" });
});

test("Suggest new topics automatically is off by default, and a switch turns it on", async ({
	page,
}) => {
	const { changes, section } = await open(page);
	const auto = section.getByRole("switch", {
		name: "Suggest new topics automatically",
	});
	await expect(auto).not.toBeChecked();
	await expect(section).toContainText(
		"once a week at most, and only once 30 new stories have no topic.",
	);
	await auto.press("Space");
	await expect(auto).toBeChecked();
	await expect.poll(() => changes).toEqual([{ topic_suggestions_auto: true }]);
	await expectAccessibleInBothSchemes(page, { screenshot: "auto-topics" });
});

test("Automatic summaries a day shows its stored number", async ({ page }) => {
	const { section } = await open(page, { automatic_summaries_per_day: 0 });
	await expect(
		section.getByRole("button", { name: /Automatic summaries a day/ }),
	).toContainText("No daily limit");
});
test("Show the model is off by default and remembered on this device", async ({
	page,
}) => {
	const { changes, section } = await open(page);
	const shown = section.getByRole("switch", { name: "Show the model" });
	await expect(shown).not.toBeChecked();
	await shown.press("Space");
	await expect(shown).toBeChecked();
	expect(
		await page.evaluate(() => localStorage.getItem("feedora.model.shown")),
	).toBe("1");
	// A choice of this device: nothing is sent.
	expect(changes).toEqual([]);
	await page.reload();
	await expect(
		page
			.getByRole("region", { name: "AI", exact: true })
			.getByRole("switch", { name: "Show the model" }),
	).toBeChecked();
});

test("a stored language outside the 20 shows as Other with its code", async ({
	page,
}) => {
	const { section } = await open(
		page,
		{ ai_output_language: { tag: "uk", name: "Ukrainian" } },
		{ language: true },
	);
	await expect(
		section.getByRole("button", { name: /AI output language/ }),
	).toContainText("Other language…");
	await expect(section.getByLabel("Language code")).toHaveValue("uk");
	await expect(section.getByText("Ukrainian", { exact: true })).toBeVisible();
	await expectAccessibleInBothSchemes(page, { screenshot: "stored" });
});

test("a change that fails to save shows the stored language again", async ({
	page,
}) => {
	const { section } = await open(
		page,
		{ ai_output_language: { tag: "uk", name: "Ukrainian" } },
		{ failing: true, language: true },
	);
	const select = section.getByRole("button", { name: /AI output language/ });
	await select.click();
	await page.getByRole("option", { name: "French" }).click();
	await expect(page.getByText("Couldn't save the setting.")).toBeVisible();
	await expect(select).toContainText("Other language…");
	await expect(section.getByLabel("Language code")).toHaveValue("uk");
});

test("Same as interface names the interface language it follows", async ({
	page,
}) => {
	const { section } = await open(
		page,
		{ interface_language: "en" },
		{ language: true },
	);
	await expect(
		section.getByRole("button", { name: /AI output language/ }),
	).toContainText("Same as interface (English)");
});

test.describe("in a French browser", () => {
	test.use({ locale: "fr-FR" });

	test("Same as interface follows what Automatic chose, saved for the AI", async ({
		page,
	}) => {
		// As on a new install: no device has saved its choice yet.
		const { changes, section } = await open(
			page,
			{ automatic_language: null },
			{ language: true },
		);
		await expect(
			section.getByRole("button", { name: /Langue de sortie de l’IA/ }),
		).toContainText("Identique à l’interface (Français)");
		await expect.poll(() => changes).toEqual([{ automatic_language: "fr" }]);
	});
});

const EMPTY: ModelSetting = {
	provider_id: null,
	model: null,
	max_input_tokens: 32_000,
	price_in: null,
	price_out: null,
	extra_instructions: "",
	extra_json: null,
	voice: null,
	routing: "balanced",
};
const PROVIDER: Provider = {
	id: 1,
	name: "OpenAI",
	base_url: "https://api.openai.com/v1",
	key_last4: "abcd",
	needs_key: false,
	used_by: [],
};
// Three silent MP3 frames, as the backend tests use.
const SILENCE = new URL(
	"../../backend/tests/fixtures/ai/speech/silence.mp3",
	import.meta.url,
).pathname;
const LISTED = [
	{ id: "gpt-5", context_length: 400_000, price_in: 1.25, price_out: 10 },
	{ id: "gpt-5-mini", context_length: 400_000, price_in: 0.25, price_out: 2 },
	// A small local model: its limit is under the lowest one Feedora takes.
	{ id: "tiny", context_length: 2048, price_in: null, price_out: null },
];

/** The Enter that confirms what an input method composes (Japanese, Chinese,
    Korean), which a test can't type. */
async function composingEnter(field: Locator) {
	await field.dispatchEvent("keydown", {
		key: "Enter",
		code: "Enter",
		isComposing: true,
		bubbles: true,
	});
}

/** Serves the model settings as the server keeps them, recording each PUT:
    a model left without a limit gets the listed one. */
async function serveModels(page: Page, providers: Provider[] = [PROVIDER]) {
	const stored: ModelSettings = {
		text: EMPTY,
		chat: EMPTY,
		speech: EMPTY,
		discovery: EMPTY,
		preview_characters: 128,
	};
	const sent: { kind: string; body: ModelSettingChange }[] = [];
	await page.route("/api/providers", (route) =>
		route.fulfill({ json: providers }),
	);
	await page.route(/\/api\/providers\/\d+\/models$/, (route) =>
		route.fulfill({ json: { fetched_at: null, models: LISTED } }),
	);
	await page.route(
		(url) => url.pathname.startsWith("/api/ai/models"),
		(route) => {
			const request = route.request();
			if (request.method() === "PUT") {
				const kind = new URL(request.url()).pathname.split("/").at(-1) as
					| "text"
					| "chat"
					| "speech";
				const body: ModelSettingChange = request.postDataJSON();
				sent.push({ kind, body });
				const listed = LISTED.find((model) => model.id === body.model);
				stored[kind] =
					body.provider_id == null
						? EMPTY
						: ({
								...EMPTY,
								...body,
								max_input_tokens:
									body.max_input_tokens ?? listed?.context_length ?? 32_000,
							} as ModelSetting);
				return route.fulfill({ json: stored[kind] });
			}
			return route.fulfill({ json: stored });
		},
	);
	return sent;
}

test("Text generation takes a provider, a listed model and its details", async ({
	page,
}) => {
	let sent: Awaited<ReturnType<typeof serveModels>> = [];
	const { section } = await open(
		page,
		{},
		{
			serve: async () => {
				sent = await serveModels(page);
			},
		},
	);
	const text = section.getByRole("region", { name: "Text generation" });
	const provider = text.getByRole("button", { name: /Provider/ });
	await expect(provider).toContainText("Not set up");
	await expect(text.getByLabel("Model")).toHaveCount(0);

	await provider.click();
	await page.getByRole("option", { name: "OpenAI" }).click();
	const model = await modelBox(page, text);
	await model.fill("MINI");
	await page.getByRole("option", { name: "gpt-5-mini" }).click();
	await expect.poll(() => sent.length).toBe(1);
	expect(sent[0]).toEqual({
		kind: "text",
		body: {
			provider_id: 1,
			model: "gpt-5-mini",
			price_in: 0.25,
			price_out: 2,
			extra_instructions: "",
			extra_json: null,
			voice: null,
			routing: "balanced",
		},
	});
	// Only OpenRouter takes a routing mode.
	await expect(text.getByRole("button", { name: /Routing/ })).toHaveCount(0);
	const limit = text.getByLabel("Max input tokens");
	await expect(limit).toHaveValue("400000");
	await expect(text.getByText("only a starting value")).toHaveCount(0);

	await limit.fill("3000");
	await limit.blur();
	await expect(text.getByText("At least 4,000 tokens.")).toBeVisible();
	await limit.fill("50000");
	await text.getByLabel("Extra instructions").click();
	await expect.poll(() => sent.at(-1)?.body.max_input_tokens).toBe(50_000);
	await text.getByLabel("Extra instructions").fill("Write for a beginner.");
	await text
		.getByRole("button", { name: "Prices and extra request JSON" })
		.click();
	await expect
		.poll(() => sent.at(-1)?.body.extra_instructions)
		.toBe("Write for a beginner.");
	await expect(text.getByLabel("Input price")).toHaveValue("0.25");
	const json = text.getByLabel("Extra request JSON", { exact: true });
	await json.fill('{"model": "x"}');
	await json.blur();
	await expect(
		text.getByText("Feedora sets model, messages and stream itself."),
	).toBeVisible();
	await expectAccessibleInBothSchemes(page, { screenshot: "text" });
	await json.fill('{"top_p": 0.9}');
	await text.getByLabel("Input price").click();
	await expect.poll(() => sent.at(-1)?.body.extra_json).toEqual({ top_p: 0.9 });
	expect(sent.length).toBe(4);
});

test("Text generation and Chat on OpenRouter take a routing mode", async ({
	page,
}) => {
	let sent: Awaited<ReturnType<typeof serveModels>> = [];
	const { section } = await open(
		page,
		{},
		{
			serve: async () => {
				sent = await serveModels(page, [
					{
						...PROVIDER,
						id: 2,
						name: "OpenRouter",
						base_url: "https://openrouter.ai/api/v1",
					},
				]);
			},
		},
	);
	const text = section.getByRole("region", { name: "Text generation" });
	await text.getByRole("button", { name: /Provider/ }).click();
	await page.getByRole("option", { name: "OpenRouter" }).click();
	const model = await modelBox(page, text);
	await model.fill("gpt-5-mini");
	await page.getByRole("option", { name: "gpt-5-mini" }).click();
	const routing = text.getByRole("button", { name: /Routing/ });
	await expect(routing).toContainText("Balanced (price and speed)");
	await routing.click();
	await page.getByRole("option", { name: "Floor (cheapest)" }).click();
	await expect
		.poll(() => sent.at(-1))
		.toMatchObject({
			kind: "text",
			body: { provider_id: 2, model: "gpt-5-mini", routing: "floor" },
		});
	await expect(routing).toContainText("Floor (cheapest)");
	await expectAccessibleInBothSchemes(page, { screenshot: "routing" });
});

test("Chat is the same as Text generation until it gets a provider", async ({
	page,
}) => {
	let sent: Awaited<ReturnType<typeof serveModels>> = [];
	const { section } = await open(
		page,
		{},
		{
			serve: async () => {
				sent = await serveModels(page);
			},
		},
	);
	const chat = section.getByRole("region", { name: "Chat" });
	const provider = chat.getByRole("button", { name: /Provider/ });
	await expect(provider).toContainText("Same as Text generation");
	await expect(chat.getByLabel("Max input tokens")).toHaveCount(0);

	await provider.click();
	await page.getByRole("option", { name: "OpenAI" }).click();
	// Any name, not only a listed one.
	const model = await modelBox(page, chat);
	await model.fill("my-own-model");
	await model.press("Enter");
	await expect(chat.getByLabel("Max input tokens")).toHaveValue("32000");
	await expect(chat.getByLabel("Max input tokens")).toHaveAccessibleDescription(
		/^The provider doesn't say .* only a starting value\. Longer articles/,
	);
	expect(sent.at(-1)).toMatchObject({
		kind: "chat",
		body: { provider_id: 1, model: "my-own-model", price_in: null },
	});

	await provider.click();
	await page.getByRole("option", { name: "Same as Text generation" }).click();
	await expect
		.poll(() => sent.at(-1))
		.toEqual({
			kind: "chat",
			body: { provider_id: null },
		});
	await expect(chat.getByLabel("Max input tokens")).toHaveCount(0);
});

test("Feed discovery is the same as Text generation until it gets a provider", async ({
	page,
}) => {
	let sent: Awaited<ReturnType<typeof serveModels>> = [];
	const { section } = await open(
		page,
		{},
		{
			serve: async () => {
				sent = await serveModels(page);
			},
		},
	);
	const discovery = section.getByRole("region", { name: "Feed discovery" });
	const provider = discovery.getByRole("button", { name: /Provider/ });
	await expect(provider).toContainText("Same as Text generation");
	await expect(discovery.getByLabel("Voice")).toHaveCount(0);

	await provider.click();
	await page.getByRole("option", { name: "OpenAI" }).click();
	const model = await modelBox(page, discovery);
	await model.fill("a-coding-model");
	await model.press("Enter");
	await expect(discovery.getByLabel("Max input tokens")).toHaveValue("32000");
	expect(sent.at(-1)).toMatchObject({
		kind: "discovery",
		body: { provider_id: 1, model: "a-coding-model" },
	});
});

test("Speech takes a model, a voice and a price per character, with a Preview", async ({
	page,
}) => {
	let sent: Awaited<ReturnType<typeof serveModels>> = [];
	let previews = 0;
	const { section } = await open(
		page,
		{},
		{
			serve: async () => {
				sent = await serveModels(page);
				await page.route("/api/ai/speech-preview", (route) => {
					previews += 1;
					return previews === 1
						? route.fulfill({
								status: 502,
								contentType: "application/problem+json",
								json: { code: "ai_bad_key", detail: "Refused" },
							})
						: route.fulfill({
								contentType: "audio/mpeg",
								path: SILENCE,
							});
				});
			},
		},
	);
	const speech = section.getByRole("region", { name: "Speech" });
	const provider = speech.getByRole("button", { name: /Provider/ });
	await expect(provider).toContainText("Not set up");
	await provider.click();
	await page.getByRole("option", { name: "OpenAI" }).click();
	const model = await modelBox(page, speech);
	await model.fill("elevenlabs/eleven-v3");
	await model.press("Enter");
	// The model's first known voice, and no price from a per-token list.
	await expect
		.poll(() => sent.at(-1))
		.toEqual({
			kind: "speech",
			body: {
				provider_id: 1,
				model: "elevenlabs/eleven-v3",
				price_in: null,
				price_out: null,
				extra_instructions: "",
				extra_json: null,
				voice: "adam",
				routing: "balanced",
			},
		});
	await expect(speech.getByLabel("Max input tokens")).toHaveCount(0);
	await expect(speech.getByLabel("Extra instructions")).toHaveCount(0);

	const voice = await modelBox(page, speech, "Voice");
	const preview = speech.getByRole("button", { name: "Preview" });
	await expect(voice).toHaveValue("adam");
	await voice.fill("GEO");
	// Not before the typed voice is saved, which the server would speak.
	// The open list hides the rest of the page from the accessibility tree.
	await expect(
		speech.getByRole("button", { name: "Preview", includeHidden: true }),
	).toBeDisabled();
	await page.getByRole("option", { name: "george" }).click();
	await expect.poll(() => sent.at(-1)?.body.voice).toBe("george");
	await expect(preview).toBeEnabled();

	await preview.click();
	await expect(speech.getByRole("status")).toContainText(
		"Your AI provider refused the API key",
	);
	await preview.click();
	// Without a price, the call's size; its cost once one is set.
	await expect(speech.getByRole("status")).toContainText(
		"a paid call of 128 characters;",
	);
	expect(previews).toBe(2);

	await speech
		.getByRole("button", { name: "Prices and extra request JSON" })
		.click();
	await speech.getByLabel("Price per 1M characters").fill("30");
	const json = speech.getByLabel("Extra request JSON", { exact: true });
	await json.click();
	await expect.poll(() => sent.at(-1)?.body.price_in).toBe(30);
	await expect(speech.getByRole("status")).toContainText(
		"a paid call of 128 characters, $0.0038 at the price set;",
	);
	await json.fill('{"voice": "x"}');
	await json.blur();
	await expect(
		speech.getByText(
			"Feedora sets model, input, voice and response_format itself.",
		),
	).toBeVisible();
	await expectAccessibleInBothSchemes(page, { screenshot: "speech" });
});

test("Speech lists the speech models, with their voices and price", async ({
	page,
}) => {
	let sent: Awaited<ReturnType<typeof serveModels>> = [];
	const { section } = await open(
		page,
		{},
		{
			serve: async () => {
				sent = await serveModels(page);
				// OpenRouter says what each model answers with; registered last,
				// this route answers in place of the short list.
				await page.route("/api/providers/1/models", (route) =>
					route.fulfill({
						json: {
							fetched_at: null,
							models: [
								{
									id: "elevenlabs/eleven-v4",
									context_length: null,
									price_in: 80,
									price_out: 0,
									outputs: ["speech"],
									voices: ["george", "sarah"],
								},
								{
									id: "openai/gpt-5-mini",
									context_length: 400_000,
									price_in: 0.25,
									price_out: 2,
									outputs: ["text"],
									voices: [],
								},
							],
						},
					}),
				);
			},
		},
	);
	const text = section.getByRole("region", { name: "Text generation" });
	await text.getByRole("button", { name: /Provider/ }).click();
	await page.getByRole("option", { name: "OpenAI" }).click();
	(await modelBox(page, text)).click();
	await expect(page.getByRole("option")).toHaveText(["openai/gpt-5-mini"]);
	await page.keyboard.press("Escape");

	const speech = section.getByRole("region", { name: "Speech" });
	await speech.getByRole("button", { name: /Provider/ }).click();
	await page.getByRole("option", { name: "OpenAI" }).click();
	await (await modelBox(page, speech)).click();
	await expect(page.getByRole("option")).toHaveText(["elevenlabs/eleven-v4"]);
	await page.getByRole("option", { name: "elevenlabs/eleven-v4" }).click();
	await expect
		.poll(() => sent.at(-1)?.body)
		.toMatchObject({
			model: "elevenlabs/eleven-v4",
			price_in: 80,
			voice: "george",
		});
	await (await modelBox(page, speech, "Voice")).click();
	await expect(page.getByRole("option")).toHaveText(["george", "sarah"]);
});

test("a suggestion picked with the keyboard is saved once", async ({
	page,
}) => {
	let sent: Awaited<ReturnType<typeof serveModels>> = [];
	const { section } = await open(
		page,
		{},
		{
			serve: async () => {
				sent = await serveModels(page);
			},
		},
	);
	const text = section.getByRole("region", { name: "Text generation" });
	await text.getByRole("button", { name: /Provider/ }).click();
	await page.getByRole("option", { name: "OpenAI" }).click();
	const model = await modelBox(page, text);
	await model.fill("mini");
	await model.press("ArrowDown");
	await model.press("Enter");
	await expect(text.getByLabel("Max input tokens")).toHaveValue("400000");
	await model.blur();
	expect(sent.map(({ body }) => body.model)).toEqual(["gpt-5-mini"]);
});

test("Enter that confirms an input method saves no model", async ({ page }) => {
	let sent: Awaited<ReturnType<typeof serveModels>> = [];
	const { section } = await open(
		page,
		{},
		{
			serve: async () => {
				sent = await serveModels(page);
			},
		},
	);
	const chat = section.getByRole("region", { name: "Chat" });
	await chat.getByRole("button", { name: /Provider/ }).click();
	await page.getByRole("option", { name: "OpenAI" }).click();
	const model = await modelBox(page, chat);
	await model.fill("my-own");
	await composingEnter(model);
	await model.fill("my-own-model");
	await model.press("Enter");
	await expect(chat.getByLabel("Max input tokens")).toHaveValue("32000");
	expect(sent.map(({ body }) => body.model).filter(Boolean)).toEqual([
		"my-own-model",
	]);
});

test("a picked model closes the list, and Clear empties the field", async ({
	page,
}) => {
	let sent: Awaited<ReturnType<typeof serveModels>> = [];
	const { section } = await open(
		page,
		{},
		{
			serve: async () => {
				sent = await serveModels(page);
			},
		},
	);
	const text = section.getByRole("region", { name: "Text generation" });
	await text.getByRole("button", { name: /Provider/ }).click();
	await page.getByRole("option", { name: "OpenAI" }).click();
	const model = await modelBox(page, text);
	await model.click();
	await page.getByRole("option", { name: "gpt-5-mini" }).click();
	await expect(model).toHaveValue("gpt-5-mini");
	await expect(page.getByRole("listbox")).toHaveCount(0);
	await expect(model).toHaveAttribute("aria-expanded", "false");
	await expect.poll(() => sent.length).toBe(1);

	const _clear = text.getByRole("button", { name: "Clear model" });
	// Half typed, then cleared: nothing of it is saved.
	await model.fill("gpt-5-mi");
	// With the list open, React Aria hides the rest from screen readers: the
	// mouse still reaches the button.
	await text.locator('button[aria-label="Clear model"]').click();
	await expect(model).toHaveValue("");
	await expect(model).toBeFocused();
	await expect(text.getByText("Enter a model")).toHaveCount(0);
	// Cleared is not saved until a model is chosen: the field asks for one.
	expect(sent).toHaveLength(1);
	await model.fill("gpt");
	await page.getByRole("option", { name: "gpt-5", exact: true }).click();
	await expect(page.getByRole("listbox")).toHaveCount(0);
	await expect.poll(() => sent.at(-1)?.body.model).toBe("gpt-5");
	// Typing back to the picked name keeps the list open.
	await model.press("End");
	await model.press("-");
	await model.press("Backspace");
	await expect(page.getByRole("option", { name: "gpt-5-mini" })).toBeVisible();
});

/** Scrolls `list` until `last` is in view. */
async function scrollToEnd(list: Locator, last: Locator) {
	await expect(async () => {
		await list.evaluate((element) => {
			element.scrollTop = element.scrollHeight;
		});
		await expect(last).toBeInViewport({ timeout: 200 });
	}).toPass();
}

test("the list reaches every model of a long one, rendering only some", async ({
	page,
}) => {
	const { section } = await open(
		page,
		{},
		{
			serve: async () => {
				await serveModels(page);
				// OpenRouter lists hundreds of models; registered last, this
				// route answers in place of the short list.
				const many = Array.from({ length: 400 }, (_, i) => ({
					id: `vendor/model-${String(i).padStart(3, "0")}`,
					context_length: null,
					price_in: null,
					price_out: null,
				}));
				await page.route("/api/providers/1/models", (route) =>
					route.fulfill({ json: { fetched_at: null, models: many } }),
				);
			},
		},
	);
	const text = section.getByRole("region", { name: "Text generation" });
	await text.getByRole("button", { name: /Provider/ }).click();
	await page.getByRole("option", { name: "OpenAI" }).click();
	const model = await modelBox(page, text);
	const list = page.getByRole("listbox");
	const last = page.getByRole("option", { name: "vendor/model-399" });

	await model.click();
	await scrollToEnd(list, last);
	// Only the rows in view are rendered.
	expect(await page.getByRole("option").count()).toBeLessThan(100);
	await model.press("Escape");

	// A search that matches them all, as more than the first 100 did.
	await model.fill("model");
	await scrollToEnd(list, last);
	await last.click();
	await expect(model).toHaveValue("vendor/model-399");
});

test("a listed limit under the lowest one doesn't block other saves", async ({
	page,
}) => {
	let sent: Awaited<ReturnType<typeof serveModels>> = [];
	const { section } = await open(
		page,
		{},
		{
			serve: async () => {
				sent = await serveModels(page);
			},
		},
	);
	const text = section.getByRole("region", { name: "Text generation" });
	await text.getByRole("button", { name: /Provider/ }).click();
	await page.getByRole("option", { name: "OpenAI" }).click();
	await (await modelBox(page, text)).fill("tiny");
	await page.getByRole("option", { name: "tiny" }).click();
	const limit = text.getByLabel("Max input tokens");
	await expect(limit).toHaveValue("2048");
	await expect(text.getByText("At least 4,000 tokens.")).toHaveCount(0);

	const instructions = text.getByLabel("Extra instructions");
	await instructions.fill("Be brief.");
	await limit.click();
	await expect.poll(() => sent.length).toBe(2);
	expect(sent[1]?.body).not.toHaveProperty("max_input_tokens");
	await limit.blur();
	await expect(page.getByText("Couldn't save the setting.")).toHaveCount(0);
	await expect(instructions).toHaveValue("Be brief.");
});

test("the usage table shows a month by model setting, as an estimate", async ({
	page,
}) => {
	const zero = {
		calls: 0,
		tokens_in: 0,
		tokens_out: 0,
		cost: null,
		uncosted_calls: 0,
	};
	const usage: AiUsage = {
		months: [
			"2026-11",
			"2026-10",
			"2026-09",
			"2026-08",
			"2026-07",
			"2026-06",
		].map((month) => ({
			month,
			models: [
				month === "2026-10"
					? {
							kind: "text",
							calls: 31,
							tokens_in: 152_000,
							tokens_out: 12_400,
							cost: 0.0042,
							uncosted_calls: 0,
						}
					: { kind: "text", ...zero },
				month === "2026-10"
					? {
							kind: "chat",
							calls: 2,
							tokens_in: 9_000,
							tokens_out: 800,
							cost: null,
							uncosted_calls: 2,
						}
					: { kind: "chat", ...zero },
			],
		})),
	};
	const { section } = await open(
		page,
		{},
		{
			serve: () =>
				page.route("/api/ai/usage", (route) => route.fulfill({ json: usage })),
		},
	);
	const group = section.getByRole("region", { name: "Usage" });
	await expect(group).toContainText("An estimate in US dollars");
	const table = group.getByRole("table", { name: "November 2026" });
	// A month with no calls shows 0.
	await expect(table.getByRole("row")).toHaveText([
		"FeatureCallsEstimated costInput tokensOutput tokens",
		"Text generation0$0.0000",
		"Chat0$0.0000",
		"Total0$0.0000",
	]);
	await group.getByRole("button", { name: /Month/ }).click();
	await page.getByRole("option", { name: "October 2026" }).click();
	const october = group.getByRole("table", { name: "October 2026" });
	await expect(october.getByRole("row")).toHaveText([
		"FeatureCallsEstimated costInput tokensOutput tokens",
		"Text generation31$0.0042152,00012,400",
		"Chat2unknown9,000800",
		"Total33$0.0042, plus 2 calls without a price161,00013,200",
	]);
	await expectAccessibleInBothSchemes(page, { screenshot: "usage" });
});

test("the usage table below the fold leaves the page still, scrolling only its pane", async ({
	page,
}) => {
	// Short enough that the table ends below the window.
	await page.setViewportSize({
		width: page.viewportSize()?.width ?? 0,
		height: 400,
	});
	const zero = {
		calls: 0,
		tokens_in: 0,
		tokens_out: 0,
		cost: null,
		uncosted_calls: 0,
	};
	const usage: AiUsage = {
		months: [{ month: "2026-11", models: [{ kind: "text", ...zero }] }],
	};
	const { section } = await open(
		page,
		{},
		{
			serve: () =>
				page.route("/api/ai/usage", (route) => route.fulfill({ json: usage })),
		},
	);
	await expect(
		section.getByRole("table", { name: "November 2026" }),
	).toBeVisible();
	// The caption, hidden but laid out at the table's top, made the document
	// taller than the window: the whole app scrolled up past the sidebar.
	const root = await page.evaluate(() => {
		const { scrollHeight, clientHeight } = document.documentElement;
		return { scrollHeight, clientHeight };
	});
	expect(root.scrollHeight).toBe(root.clientHeight);
});

test("the usage table says when it can't load, with a retry", async ({
	page,
}) => {
	let failing = true;
	const { section } = await open(
		page,
		{},
		{
			serve: () =>
				page.route("/api/ai/usage", (route) =>
					failing
						? route.fulfill({
								status: 500,
								contentType: "application/problem+json",
								json: { code: "internal_error", detail: "Internal error" },
							})
						: route.fulfill({
								json: {
									months: [
										{
											month: "2026-11",
											models: [
												{
													kind: "text",
													calls: 1,
													tokens_in: 10,
													tokens_out: 1,
													cost: 0.5,
													uncosted_calls: 0,
												},
											],
										},
									],
								} satisfies AiUsage,
							}),
				),
		},
	);
	const group = section.getByRole("region", { name: "Usage" });
	// After the query's 3 retries, about 7 seconds.
	await expect(group).toContainText(
		"Couldn't load the usage: Feedora failed to handle this. Try again.",
		{
			timeout: 15_000,
		},
	);
	failing = false;
	await group.getByRole("button", { name: "Try again" }).click();
	await expect(
		group.getByRole("table", { name: "November 2026" }),
	).toContainText("Text generation1$0.50");
});

test("Prefer this browser's translator is off by default, remembered on this device", async ({
	page,
}) => {
	await page.addInitScript(() => {
		Object.assign(window, { Translator: {} });
	});
	const { changes, section } = await open(page);
	const onDevice = section.getByRole("switch", {
		name: "Prefer this browser's translator",
	});
	await expect(onDevice).not.toBeChecked();
	await onDevice.press("Space");
	await expect(onDevice).toBeChecked();
	await onDevice.scrollIntoViewIfNeeded();
	await expectAccessibleInBothSchemes(page, {
		screenshot: "translate-on-device",
	});
	expect(
		await page.evaluate(() =>
			localStorage.getItem("feedora.translateOnDevice"),
		),
	).toBe("1");
	expect(changes).toEqual([]);
});

test("Prefer this browser's translator shows only where the browser has a translator", async ({
	page,
}) => {
	await page.addInitScript(() => {
		Reflect.deleteProperty(window, "Translator");
	});
	const { section } = await open(page);
	await expect(
		section.getByRole("switch", { name: "Show the model" }),
	).toBeVisible();
	await expect(
		section.getByRole("switch", { name: "Prefer this browser's translator" }),
	).toHaveCount(0);
});
