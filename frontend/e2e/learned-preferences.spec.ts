// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import { expectAccessibleInBothSchemes } from "./axe";
import { serveStatus } from "./status";

/** Serves the reset, answering `status`, and counts the resets. */
async function serveReset(page: Page, status = 204) {
	const resets: string[] = [];
	await page.route("/api/settings/reset-preferences", (route) => {
		resets.push(route.request().method());
		return status === 204
			? route.fulfill({ status })
			: route.fulfill({
					status,
					contentType: "application/problem+json",
					json: { code: "internal_error", detail: "Internal error" },
				});
	});
	return resets;
}

async function openDialog(page: Page) {
	await page.goto("/settings#reading");
	const zone = page.getByRole("region", { name: "Recommendations" });
	await zone.getByRole("button", { name: "Reset learned preferences" }).click();
	const dialog = page.getByRole("alertdialog", {
		name: "Reset learned preferences?",
	});
	await expect(dialog).toBeVisible();
	return dialog;
}

test("Reset learned preferences says what stays, then resets", async ({
	page,
}) => {
	await serveStatus(page);
	const resets = await serveReset(page);
	const dialog = await openDialog(page);
	await expect(dialog).toHaveAccessibleDescription(
		/Your 👍 and 👎, your topics and the reading statistics of your sources stay\./,
	);
	await expectAccessibleInBothSchemes(page, {
		screenshot: "reset-preferences",
	});

	await dialog.getByRole("button", { name: "Reset", exact: true }).click();

	await expect(dialog).toBeHidden();
	await expect(page.getByText("Learned preferences reset")).toBeVisible();
	expect(resets).toEqual(["POST"]);
});

test("Reset learned preferences resets nothing when cancelled", async ({
	page,
}) => {
	await serveStatus(page);
	const resets = await serveReset(page);
	const dialog = await openDialog(page);
	await dialog.getByRole("button", { name: "Cancel" }).click();
	await expect(dialog).toBeHidden();
	expect(resets).toEqual([]);
});

test("Reset learned preferences shows a failure in the dialog", async ({
	page,
}) => {
	await serveStatus(page);
	await serveReset(page, 500);
	const dialog = await openDialog(page);
	await dialog.getByRole("button", { name: "Reset", exact: true }).click();
	await expect(
		dialog.getByText("Feedora failed to handle this. Try again."),
	).toBeVisible();
	await expect(page.getByText("Learned preferences reset")).toHaveCount(0);
	await expect(
		dialog.getByRole("button", { name: "Reset", exact: true }),
	).toBeEnabled();
});
