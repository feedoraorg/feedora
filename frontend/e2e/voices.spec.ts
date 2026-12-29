// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import { expectAccessibleInBothSchemes } from "./axe";
import { stubSpeech } from "./speech";
import { DEFAULT_SETTINGS, serveStatus } from "./status";

const VOICES = [
	{ name: "Thomas", lang: "fr-FR" },
	{ name: "Amélie", lang: "fr-CA" },
	{ name: "Samantha", lang: "en-US" },
	{ name: "Anna", lang: "de-DE" },
	{ name: "Luciana", lang: "pt-BR" },
];

async function openAudio(page: Page, settings = {}) {
	await serveStatus(page, { time_zone: "Europe/Paris" });
	await page.route("/api/settings", (route) =>
		route.fulfill({ json: { ...DEFAULT_SETTINGS, ...settings } }),
	);
	await page.goto("/settings#audio");
	await expect(page.getByRole("main")).toBeVisible();
	return page.getByRole("region", { name: "Device voices" });
}

const said = (page: Page) => page.evaluate(() => window.spoken);

test("Settings › Audio chooses a voice per language, with a Preview at the player's speed", async ({
	page,
}) => {
	// Listed only after voiceschanged, as Chrome does.
	await stubSpeech(page, { voices: VOICES, late: true });
	await page.addInitScript(() =>
		localStorage.setItem("feedora.player.rate", "1.2"),
	);
	const voices = await openAudio(page, {
		ai_output_language: { tag: "fr", name: "French" },
	});
	await expect(voices).toContainText("Some voices work online");
	// The picker, named by its value then its language.
	const french = voices.getByRole("button", { name: /^(?!Preview).* French$/ });
	await expect(french).toContainText("Browser's choice");
	await expect(
		voices.getByRole("button", { name: "Browser's choice English" }),
	).toBeVisible();
	// English and the AI output language only: no German or Portuguese row.
	await expect(voices.getByRole("button", { name: /^Preview/ })).toHaveText([
		"Preview",
		"Preview",
	]);
	await expect(voices).not.toContainText("German");
	await expectAccessibleInBothSchemes(page, { screenshot: "settings-voices" });

	await french.click();
	await page.getByRole("option", { name: "Thomas" }).click();
	await expect(french).toContainText("Thomas");

	// The speed is set only in the player.
	await expect(voices.getByRole("slider")).toHaveCount(0);

	await voices.getByRole("button", { name: "Preview French" }).click();
	const [preview] = await said(page);
	expect(preview).toMatchObject({ lang: "fr-FR", rate: 1.2, voice: "Thomas" });
	expect(preview?.text).toMatch(/^français\. \p{L}+ \d+ \p{L}+ \d{4}\.$/u);

	// Kept on this device.
	await page.reload();
	await expect(french).toContainText("Thomas");

	// Back to the browser's own voice.
	await french.click();
	await page.getByRole("option", { name: "Browser's choice" }).click();
	await voices.getByRole("button", { name: "Preview French" }).click();
	expect((await said(page)).at(-1)).toMatchObject({
		lang: "fr",
		voice: undefined,
	});
});

test("Device voices also offer the AI output language", async ({ page }) => {
	await stubSpeech(page, { voices: VOICES });
	const voices = await openAudio(page, {
		ai_output_language: { tag: "pt-BR", name: "Portuguese (Brazil)" },
	});
	await expect(
		voices.getByRole("button", { name: "Preview Portuguese" }),
	).toBeVisible();
	// With English shown, English and Portuguese: no French or German row.
	await expect(voices.getByRole("button", { name: /^Preview/ })).toHaveCount(2);
	await expect(voices).not.toContainText("French");
	await expect(voices).not.toContainText("German");
});

test("without speech in the browser, Device voices says why", async ({
	page,
}) => {
	await page.addInitScript(() => {
		// biome-ignore lint/suspicious/noExplicitAny: removing a browser API
		delete (window as any).speechSynthesis;
	});
	const voices = await openAudio(page);
	await expect(voices).toContainText("This browser can't read aloud.");
});
