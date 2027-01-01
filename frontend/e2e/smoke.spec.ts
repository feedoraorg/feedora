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

test("the licenses of what the app includes come with it", async ({
	request,
}) => {
	const text = await (await request.get("/licenses.txt")).text();
	for (const name of [
		"react - ", // a library
		"@novnc/novnc - ", // one that loads on demand
		"## @fontsource-variable/noto-sans\n", // a font
		"## @fontsource-variable/noto-sans-jp\n",
		"## Lucide icons",
	]) {
		expect(text).toContain(name);
	}
	expect(text).toContain("SIL OPEN FONT LICENSE");
});
