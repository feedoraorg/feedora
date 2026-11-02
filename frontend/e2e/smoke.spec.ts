import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { serveStatus } from "./status";

// The app targets WCAG 2.2 AA.
const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

for (const colorScheme of ["light", "dark"] as const) {
	test(`the app opens with no accessibility violations (${colorScheme})`, async ({
		page,
	}) => {
		await page.emulateMedia({ colorScheme });
		// Console errors include what the CSP blocks.
		const errors: string[] = [];
		page.on("pageerror", (error) => errors.push(error.message));
		page.on("console", (message) => {
			if (message.type() === "error") errors.push(message.text());
		});

		await serveStatus(page);
		await page.goto("/");
		await expect(page.getByRole("main")).toBeVisible();
		await page.evaluate(() => document.fonts.ready);

		const results = await new AxeBuilder({ page })
			.withTags(WCAG_TAGS)
			.analyze();
		expect(results.violations).toEqual([]);
		expect(errors).toEqual([]);
	});
}
