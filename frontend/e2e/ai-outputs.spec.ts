// SPDX-License-Identifier: AGPL-3.0-only

import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import { settled } from "./settled";
import { serveStatus } from "./status";

// The app targets WCAG 2.2 AA.
const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

/** Serves the counts and the deletion, and records the deletions. */
async function serveOutputs(page: Page, counts: object) {
	const deletes: string[] = [];
	await page.route("/api/ai/outputs", (route) => {
		if (route.request().method() === "DELETE") {
			deletes.push(route.request().url());
			return route.fulfill({ status: 204 });
		}
		return route.fulfill({ json: counts });
	});
	return deletes;
}

async function openDialog(page: Page) {
	await page.goto("/settings#danger");
	const zone = page.getByRole("region", { name: "Danger zone" });
	await zone.getByRole("button", { name: "Delete AI outputs" }).click();
	const dialog = page.getByRole("alertdialog", { name: "Delete AI outputs?" });
	await expect(dialog).toBeVisible();
	return dialog;
}

test("Delete AI outputs shows what goes, then deletes it", async ({ page }) => {
	await serveStatus(page);
	const deletes = await serveOutputs(page, {
		summaries: 12,
		translations: 2,
		chats: 1,
	});
	const dialog = await openDialog(page);
	await expect(dialog).toHaveAccessibleDescription(
		/12 summaries, 2 translations and 1 chat are deleted\. Articles, digests and AI usage stay\./,
	);
	await settled(page);
	const results = await new AxeBuilder({ page }).withTags(WCAG_TAGS).analyze();
	expect(results.violations).toEqual([]);

	await dialog.getByRole("button", { name: "Delete" }).click();

	await expect(dialog).toBeHidden();
	await expect(page.getByText("AI outputs deleted")).toBeVisible();
	expect(deletes).toHaveLength(1);
});

test("Delete AI outputs has nothing to delete without any", async ({
	page,
}) => {
	await serveStatus(page);
	const deletes = await serveOutputs(page, {
		summaries: 0,
		translations: 0,
		chats: 0,
	});
	const dialog = await openDialog(page);
	await expect(
		dialog.getByText(
			"There are no summaries, translations or chats to delete.",
		),
	).toBeVisible();
	await expect(dialog.getByRole("button", { name: "Delete" })).toBeDisabled();
	await dialog.getByRole("button", { name: "Cancel" }).click();
	await expect(dialog).toBeHidden();
	expect(deletes).toHaveLength(0);
});
