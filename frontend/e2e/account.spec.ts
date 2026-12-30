// SPDX-License-Identifier: AGPL-3.0-only

import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import { settled } from "./settled";
import { serveStatus } from "./status";

const PROBLEM = "application/problem+json";
// The app targets WCAG 2.2 AA.
const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

/** Serves the account and records the requests that change it. */
async function serveAccount(page: Page) {
	let username = "Reader";
	const sent: { path: string; body: unknown }[] = [];
	await page.route("/api/account", (route) => {
		const request = route.request();
		if (request.method() === "PATCH") {
			const body = request.postDataJSON();
			sent.push({ path: "/api/account", body });
			username = body.username.trim();
		}
		return route.fulfill({ json: { username } });
	});
	await page.route("/api/account/password", (route) => {
		const body = route.request().postDataJSON();
		sent.push({ path: "/api/account/password", body });
		return body.current_password === "feedora at home"
			? route.fulfill({ status: 204 })
			: route.fulfill({
					status: 403,
					contentType: PROBLEM,
					json: { code: "password_wrong", detail: "Wrong." },
				});
	});
	for (const path of ["/api/auth/logout", "/api/auth/logout-all"]) {
		await page.route(path, (route) => {
			sent.push({ path, body: null });
			return route.fulfill({ status: 204 });
		});
	}
	return sent;
}

async function open(page: Page) {
	await serveStatus(page);
	const sent = await serveAccount(page);
	await page.goto("/settings#account");
	const account = page.getByRole("region", {
		name: "Account & sign-ins",
		exact: true,
	});
	await expect(account).toContainText("You sign in as Reader.");
	return { sent, account };
}

test("the password changes with the current one and the rules met", async ({
	page,
}) => {
	const { sent, account } = await open(page);
	await account.getByRole("button", { name: "Change password" }).click();
	const dialog = page.getByRole("dialog", { name: "Change password" });
	await expect(dialog.getByLabel("Current password")).toBeFocused();

	// Not sent while the new password breaks a rule.
	await dialog.getByLabel("Current password").fill("Wrong1aa");
	await dialog.getByLabel("New password").fill("reader");
	await dialog.getByRole("button", { name: "Change password" }).click();
	await expect(
		dialog.getByText("Different from the username (not yet)"),
	).toBeVisible();
	await expect(dialog.getByLabel("New password")).toBeFocused();
	expect(sent).toEqual([]);

	await dialog.getByLabel("New password").fill("a new long password");
	await expect(
		dialog.getByRole("listitem").filter({ hasText: "(not yet)" }),
	).toHaveCount(0);
	await dialog.getByRole("button", { name: "Change password" }).click();
	await expect(
		dialog.getByText("The current password is wrong."),
	).toBeVisible();
	await expect(dialog.getByLabel("Current password")).toHaveAttribute(
		"aria-invalid",
		"true",
	);
	await expect(dialog.getByLabel("Current password")).toBeFocused();
	await settled(page);
	const results = await new AxeBuilder({ page }).withTags(WCAG_TAGS).analyze();
	expect(results.violations).toEqual([]);

	await dialog.getByLabel("Current password").fill("feedora at home");
	await dialog.getByRole("button", { name: "Change password" }).click();
	await expect(dialog).toBeHidden();
	await expect(
		page.getByText("Password changed. Other devices are signed out."),
	).toBeVisible();
	expect(sent.map(({ body }) => body)).toEqual([
		{ current_password: "Wrong1aa", new_password: "a new long password" },
		{
			current_password: "feedora at home",
			new_password: "a new long password",
		},
	]);
	// The page stays open: the server keeps this device signed in.
	await expect(page).toHaveURL("/settings#account");
});

test("the username changes", async ({ page }) => {
	const { sent, account } = await open(page);
	await account.getByRole("button", { name: "Change username" }).click();
	const dialog = page.getByRole("dialog", { name: "Change username" });
	const field = dialog.getByLabel("Username");
	await expect(field).toHaveValue("Reader");
	await field.fill("Kim ");
	await dialog.getByLabel("Current password").fill("feedora at home");
	await dialog.getByLabel("Current password").press("Enter");
	await expect(dialog).toBeHidden();
	await expect(account).toContainText("You sign in as Kim.");
	expect(sent).toEqual([
		{
			path: "/api/account",
			body: { username: "Kim ", current_password: "feedora at home" },
		},
	]);
});

test("Sign out leaves this device at once, and opens sign-in", async ({
	page,
}) => {
	const { sent, account } = await open(page);
	await page.route("/api/status", (route) =>
		route.fulfill({
			status: 401,
			contentType: PROBLEM,
			json: { code: "not_signed_in", detail: "Sign in." },
		}),
	);
	await account.getByRole("button", { name: "Sign out", exact: true }).click();
	await expect(page).toHaveURL("/login");
	await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
	expect(sent).toEqual([{ path: "/api/auth/logout", body: null }]);
});

test("Sign out everywhere asks first, then opens sign-in", async ({ page }) => {
	const { sent, account } = await open(page);
	await account.getByRole("button", { name: "Sign out everywhere" }).click();
	const dialog = page.getByRole("alertdialog", {
		name: "Sign out everywhere?",
	});
	await expect(dialog).toHaveAccessibleDescription(
		/Every device, this one included, will need the password again/,
	);
	await dialog.getByRole("button", { name: "Cancel" }).click();
	await expect(dialog).toBeHidden();
	expect(sent).toEqual([]);

	await account.getByRole("button", { name: "Sign out everywhere" }).click();
	// Sign-in, reloaded, finds no session.
	await page.route("/api/status", (route) =>
		route.fulfill({
			status: 401,
			contentType: PROBLEM,
			json: { code: "not_signed_in", detail: "Sign in." },
		}),
	);
	await dialog.getByRole("button", { name: "Sign out everywhere" }).click();
	await expect(page).toHaveURL("/login");
	await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
	expect(sent).toEqual([{ path: "/api/auth/logout-all", body: null }]);
});

test("Download database is a download, not a page of the app", async ({
	page,
}) => {
	await serveStatus(page);
	await page.goto("/settings#data");
	const data = page.getByRole("region", { name: "Data" });
	await page.route("/api/database/download", (route) =>
		route.fulfill({
			contentType: "application/gzip",
			headers: { "Content-Disposition": 'attachment; filename="f.db.gz"' },
			body: Buffer.from([0x1f, 0x8b]),
		}),
	);
	const download = page.waitForEvent("download");
	await data.getByRole("link", { name: "Download database" }).click();
	// The file name comes from the server (test_database.py): a fulfilled
	// route's Content-Disposition doesn't name a download in Chromium.
	expect(new URL((await download).url()).pathname).toBe(
		"/api/database/download",
	);
	// The app's router didn't take the link.
	await expect(page).toHaveURL("/settings#data");
	await expect(data).toBeVisible();
});
