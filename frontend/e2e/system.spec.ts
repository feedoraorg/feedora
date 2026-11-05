import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { settled } from "./settled";
import { serveStatus } from "./status";

// The app targets WCAG 2.2 AA.
const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

test("Compact database shows the size it leaves", async ({ page }) => {
	await serveStatus(page);
	await page.route("/api/database", (route) =>
		route.fulfill({ json: { size: 102_500_000, unused: 3_200_000 } }),
	);
	let compacted = 0;
	await page.route("/api/database/compact", (route) => {
		compacted += 1;
		return route.fulfill({ json: { size: 99_300_000, unused: 0 } });
	});
	await page.goto("/system");
	const database = page.getByRole("region", { name: "Database" });
	await expect(database).toContainText("102.5 MB, 3.2 MB of it unused.");
	await settled(page);
	const results = await new AxeBuilder({ page }).withTags(WCAG_TAGS).analyze();
	expect(results.violations).toEqual([]);

	await database.getByRole("button", { name: "Compact database" }).click();
	await expect(page.getByText("Database compacted: 99.3 MB.")).toBeVisible();
	await expect(database).toContainText("99.3 MB, none of it unused.");
	expect(compacted).toBe(1);
});
