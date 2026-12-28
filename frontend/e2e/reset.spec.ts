// SPDX-License-Identifier: AGPL-3.0-only

import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import { settled } from "./settled";
import { serveStatus } from "./status";

const PROBLEM = "application/problem+json";
// The app targets WCAG 2.2 AA.
const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

/** Serves the reset and records the passwords sent. */
async function serveReset(page: Page) {
	const sent: unknown[] = [];
	await page.route("/api/reset", (route) => {
		const body = route.request().postDataJSON();
		sent.push(body);
		return body.password === "feedora at home"
			? route.fulfill({ status: 204 })
			: route.fulfill({
					status: 403,
					contentType: PROBLEM,
					json: { code: "password_wrong", detail: "Wrong." },
				});
	});
	return sent;
}

async function openDialog(
	page: Page,
	status: Parameters<typeof serveStatus>[1] = {},
) {
	await serveStatus(page, status);
	const sent = await serveReset(page);
	await page.goto("/settings#danger");
	const zone = page.getByRole("region", { name: "Danger zone" });
	// Each row's button shows its verb alone and is named as its row; red
	// only in its text, the filled red button being the dialog's.
	await expect(zone.getByRole("button")).toHaveText(["Delete…", "Reset…"]);
	const opener = zone.getByRole("button", { name: "Reset Feedora" });
	await expect(opener).not.toHaveCSS(
		"background-color",
		await opener.evaluate((button) => getComputedStyle(button).color),
	);
	await opener.click();
	const dialog = page.getByRole("alertdialog", { name: "Reset Feedora?" });
	await expect(dialog).toHaveAccessibleDescription(
		/^Every article, source and setting is deleted, with the account\./,
	);
	return { sent, dialog };
}

test("Reset Feedora needs the word and the password, then opens setup", async ({
	page,
}) => {
	const { sent, dialog } = await openDialog(page);
	// Download database comes first.
	await expect(
		dialog.getByRole("link", { name: "Download database" }),
	).toHaveAttribute("href", "/api/database/download");
	const reset = dialog.getByRole("button", { name: "Reset Feedora" });
	await dialog.getByLabel("Current password").fill("Wrong1aa");
	await expect(reset).toBeDisabled();
	await dialog.getByLabel("Type “reset” to confirm").fill("Reset");
	await reset.click();
	await expect(
		dialog.getByText("The current password is wrong."),
	).toBeVisible();
	await settled(page);
	const results = await new AxeBuilder({ page }).withTags(WCAG_TAGS).analyze();
	expect(results.violations).toEqual([]);

	await page.evaluate(() => {
		localStorage.setItem("feedora.appearance", '{"theme":"dark"}');
		localStorage.setItem("elsewhere", "kept");
	});
	// Setup, reloaded, finds no account.
	await page.route("/api/status", (route) =>
		route.fulfill({
			status: 401,
			contentType: PROBLEM,
			json: { code: "setup_required", detail: "Create the account." },
		}),
	);
	await dialog.getByLabel("Current password").fill("feedora at home");
	await reset.click();
	await expect(page).toHaveURL("/setup");
	await expect(
		page.getByRole("button", { name: "Create the account" }),
	).toBeVisible();
	expect(sent).toEqual([
		{ password: "Wrong1aa" },
		{ password: "feedora at home" },
	]);
	// This device forgets what it kept, as on a first launch.
	expect(
		await page.evaluate(() => [
			localStorage.getItem("feedora.appearance"),
			localStorage.getItem("elsewhere"),
		]),
	).toEqual([null, "kept"]);
});

test("the reset says what becomes of the browser's sign-ins", async ({
	page,
}) => {
	const { dialog } = await openDialog(page, { browser: "ready" });
	// Read out with the question.
	await expect(dialog).toHaveAccessibleDescription(
		/The signed-in browser is signed out of every site\.$/,
	);
	await settled(page);
	await page.screenshot({ path: test.info().outputPath("ready.png") });

	await openDialog(page, { browser: "unreachable" });
	await expect(dialog).toContainText(
		"The signed-in browser isn't reachable, so it keeps its sign-ins",
	);
});

test("Cancel resets nothing", async ({ page }) => {
	const { sent, dialog } = await openDialog(page);
	await dialog.getByRole("button", { name: "Cancel" }).click();
	await expect(dialog).toBeHidden();
	expect(sent).toEqual([]);
});
