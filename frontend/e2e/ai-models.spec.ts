import { expect, type Page, test } from "@playwright/test";
import type { Settings } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { DEFAULT_SETTINGS, serveStatus } from "./status";

/** Serves the settings from `stored` over the defaults, recording each change. */
async function open(
	page: Page,
	stored: Partial<Settings> = {},
	{ failing = false } = {},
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
	await page.goto("/settings#models");
	const section = page.getByRole("region", { name: "AI models" });
	await expect(section).toContainText("Feedora sets no spending limit");
	return { changes, section };
}

test("the output language is one of 20, or any code that names a language", async ({
	page,
}) => {
	const { changes, section } = await open(page);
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

test("a stored language outside the 20 shows as Other with its code", async ({
	page,
}) => {
	const { section } = await open(page, {
		ai_output_language: { tag: "uk", name: "Ukrainian" },
	});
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
		{ failing: true },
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
	const { section } = await open(page, { interface_language: "en" });
	await expect(
		section.getByRole("button", { name: /AI output language/ }),
	).toContainText("Same as interface (English)");
});
