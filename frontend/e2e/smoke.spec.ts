// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "@playwright/test";
import { expectAccessibleInBothSchemes } from "./axe";
import { serveStatus } from "./status";

test("the app opens with no accessibility violations", async ({ page }) => {
	// Console errors include what the CSP blocks.
	const errors: string[] = [];
	page.on("pageerror", (error) => errors.push(error.message));
	page.on("console", (message) => {
		if (message.type() === "error") errors.push(message.text());
	});

	await serveStatus(page);
	await page.goto("/");
	await expect(page.getByRole("main")).toBeVisible();

	await expectAccessibleInBothSchemes(page);
	expect(errors).toEqual([]);
});
