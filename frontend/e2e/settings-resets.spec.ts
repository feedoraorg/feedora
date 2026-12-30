// SPDX-License-Identifier: AGPL-3.0-only

import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import type { Settings } from "../src/lib/apiTypes";
import { settled } from "./settled";
import { DEFAULT_SETTINGS, serveStatus } from "./status";

// The app targets WCAG 2.2 AA.
const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];
const RESET_AT = "2026-12-07T12:00:00Z";

/** Keeps choices on this device, as earlier visits would have. */
async function keepChoices(page: Page) {
	await page.addInitScript(() => {
		// Only before the first start: a reload must see what the reset left.
		if (sessionStorage.getItem("seeded")) return;
		sessionStorage.setItem("seeded", "1");
		localStorage.setItem(
			"feedora.appearance",
			'{"theme":"dark","reader_size":"l"}',
		);
		localStorage.setItem("feedora.compact", "1");
		localStorage.setItem("feedora.player.rate", "1.5");
		localStorage.setItem("feedora.player.digest.12", "300");
		localStorage.setItem("feedora.language", "en");
	});
}

/** The keys this device keeps for Feedora; none while the page reloads. */
function kept(page: Page) {
	return page
		.evaluate(() =>
			Object.keys(localStorage)
				.filter((key) => key.startsWith("feedora."))
				.sort(),
		)
		.catch(() => []);
}

async function openData(page: Page) {
	await page.goto("/settings#data");
	const group = page.getByRole("region", {
		name: "Reset settings",
		exact: true,
	});
	await expect(group).toBeVisible();
	return group;
}

test("Reset this device's settings forgets this browser's choices, positions kept", async ({
	page,
}) => {
	await serveStatus(page);
	await keepChoices(page);
	const changes: unknown[] = [];
	page.on("request", (request) => {
		if (request.url().includes("/api/settings") && request.method() !== "GET")
			changes.push(request.url());
	});
	const group = await openData(page);
	await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
	await group
		.getByRole("button", { name: "Reset this device's settings" })
		.click();
	const dialog = page.getByRole("alertdialog", {
		name: "Reset this device's settings?",
	});
	await expect(dialog).toHaveAccessibleDescription(
		/Where you stopped in audio stays/,
	);
	await settled(page);
	const results = await new AxeBuilder({ page }).withTags(WCAG_TAGS).analyze();
	expect(results.violations).toEqual([]);

	// Cancel keeps everything.
	await dialog.getByRole("button", { name: "Cancel" }).click();
	expect(await kept(page)).toContain("feedora.compact");

	await group
		.getByRole("button", { name: "Reset this device's settings" })
		.click();
	await dialog.getByRole("button", { name: "Reset", exact: true }).click();
	await expect(page.locator("html")).not.toHaveAttribute("data-theme");
	await expect(page.locator("html")).toHaveAttribute("data-reader-size", "m");
	await expect
		.poll(() => kept(page))
		.toEqual(["feedora.language", "feedora.player.digest.12"]);
	// Closed before the reload, so it doesn't open again.
	await expect(group).toBeVisible();
	await expect(dialog).toBeHidden();
	expect(changes).toEqual([]);
});

test("Reset all settings resets the account's, then this device's choices", async ({
	page,
}) => {
	await serveStatus(page);
	await keepChoices(page);
	let settings: Settings = { ...DEFAULT_SETTINGS, fetch_interval_minutes: 120 };
	let resets = 0;
	await page.route("/api/settings", (route) =>
		route.fulfill({ json: settings }),
	);
	await page.route("/api/settings/reset", (route) => {
		resets += 1;
		settings = { ...DEFAULT_SETTINGS, devices_reset_at: RESET_AT };
		return route.fulfill({ json: settings });
	});
	const group = await openData(page);
	await group.getByRole("button", { name: "Reset all settings" }).click();
	const dialog = page.getByRole("alertdialog", { name: "Reset all settings?" });
	// A privacy choice isn't turned back on behind your back.
	await expect(dialog).toHaveAccessibleDescription(
		/These stay: the time zone, Keep article text and Keep audio files, Automatic summaries a day, Use reading activity for recommendations,/,
	);
	await expect(group).toContainText(
		"The time zone, Keep article text, Keep audio" +
			" files, Automatic summaries a day and Use reading" +
			" activity stay.",
	);
	await dialog.getByRole("button", { name: "Reset", exact: true }).click();
	await expect(page.locator("html")).not.toHaveAttribute("data-theme");
	await expect
		.poll(() => kept(page))
		.toEqual([
			"feedora.language",
			"feedora.player.digest.12",
			"feedora.resetAt",
		]);
	expect(resets).toBe(1);

	// A choice made after the reset stays at the next start.
	await page.evaluate(() => localStorage.setItem("feedora.compact", "1"));
	await page.reload();
	await expect(page.getByRole("main")).toBeVisible();
	expect(await kept(page)).toContain("feedora.compact");
});

test("another device forgets its choices at its next start after a reset", async ({
	page,
}) => {
	await serveStatus(page);
	await keepChoices(page);
	await page.route("/api/settings", (route) =>
		route.fulfill({
			json: { ...DEFAULT_SETTINGS, devices_reset_at: RESET_AT },
		}),
	);
	await page.goto("/");
	await expect
		.poll(() => kept(page))
		.toEqual([
			"feedora.language",
			"feedora.player.digest.12",
			"feedora.resetAt",
		]);
	await expect(page.locator("html")).not.toHaveAttribute("data-theme");
});
