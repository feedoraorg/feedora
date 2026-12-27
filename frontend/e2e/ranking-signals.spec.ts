// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import { expectAccessibleInBothSchemes } from "./axe";
import { serveStatus } from "./status";

/** Serves the counts and the erasing, and records the erasings. */
async function serveSignals(
	page: Page,
	counts: object,
	failing: { get?: boolean; erase?: boolean } = {},
) {
	const erased: string[] = [];
	const failure = {
		status: 500,
		contentType: "application/problem+json",
		json: { code: "internal_error", detail: "Internal error" },
	};
	await page.route("/api/settings/ranking-signals", (route) => {
		if (route.request().method() === "DELETE") {
			erased.push(route.request().url());
			return route.fulfill(failing.erase ? failure : { status: 204 });
		}
		return route.fulfill(failing.get ? failure : { json: counts });
	});
	return erased;
}

async function openDialog(page: Page) {
	await page.goto("/settings#reading");
	const zone = page.getByRole("region", { name: "Recommendations" });
	await zone.getByRole("button", { name: "Erase ranking signals" }).click();
	const dialog = page.getByRole("alertdialog", {
		name: "Erase ranking signals?",
	});
	await expect(dialog).toBeVisible();
	return dialog;
}

test("Erase ranking signals shows what goes, offers a download, then erases", async ({
	page,
}) => {
	await serveStatus(page);
	const erased = await serveSignals(page, {
		feedback: 30,
		reading: 1,
		ai_actions: 4,
	});
	const dialog = await openDialog(page);
	await expect(dialog).toHaveAccessibleDescription(
		/The 👍 or 👎 of 30 articles, the reading time of 1 article and the AI actions on 4 articles are erased\./,
	);
	await expect(
		dialog.getByRole("link", { name: "Download database" }),
	).toHaveAttribute("href", "/api/database/download");
	await expectAccessibleInBothSchemes(page, { screenshot: "erase-signals" });

	await dialog.getByRole("button", { name: "Erase", exact: true }).click();

	await expect(dialog).toBeHidden();
	await expect(page.getByText("Ranking signals erased")).toBeVisible();
	expect(erased).toHaveLength(1);
});

test("Erase ranking signals has nothing to erase without any", async ({
	page,
}) => {
	await serveStatus(page);
	const erased = await serveSignals(page, {
		feedback: 0,
		reading: 0,
		ai_actions: 0,
	});
	const dialog = await openDialog(page);
	await expect(
		dialog.getByText(
			"There are no 👍, 👎, reading times or AI actions to erase.",
		),
	).toBeVisible();
	await expect(
		dialog.getByRole("button", { name: "Erase", exact: true }),
	).toBeDisabled();
	await dialog.getByRole("button", { name: "Cancel" }).click();
	await expect(dialog).toBeHidden();
	expect(erased).toHaveLength(0);
});

test("Erase ranking signals shows a failed erasing in the dialog", async ({
	page,
}) => {
	await serveStatus(page);
	await serveSignals(
		page,
		{ feedback: 2, reading: 0, ai_actions: 0 },
		{ erase: true },
	);
	const dialog = await openDialog(page);
	await dialog.getByRole("button", { name: "Erase", exact: true }).click();
	await expect(
		dialog.getByText("Feedora failed to handle this. Try again."),
	).toBeVisible();
	await expect(page.getByText("Ranking signals erased")).toHaveCount(0);
	await expect(
		dialog.getByRole("button", { name: "Erase", exact: true }),
	).toBeEnabled();
});

test("Erase ranking signals can't erase when the counts fail", async ({
	page,
}) => {
	await serveStatus(page);
	await serveSignals(page, {}, { get: true });
	const dialog = await openDialog(page);
	// The counts query retries a server error 3 times first (about 7 s).
	await expect(
		dialog.getByText("Feedora failed to handle this. Try again."),
	).toBeVisible({
		timeout: 15_000,
	});
	await expect(
		dialog.getByRole("button", { name: "Erase", exact: true }),
	).toBeDisabled();
});
