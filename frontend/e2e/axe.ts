// SPDX-License-Identifier: AGPL-3.0-only

import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import { settled } from "./settled";

// The app targets WCAG 2.2 AA.
export const WCAG_TAGS = [
	"wcag2a",
	"wcag2aa",
	"wcag21a",
	"wcag21aa",
	"wcag22aa",
];

/** Checks that no heading skips a level, which axe has outside WCAG. */
export async function expectHeadingsInOrder(page: Page): Promise<void> {
	const { violations } = await new AxeBuilder({ page })
		.withRules(["heading-order"])
		.analyze();
	expect(violations).toEqual([]);
}

/** Checks the page with axe in the light, then the dark colour scheme, so a
 * flow runs once and its screens are checked in both. The page is left dark.
 *
 * `include` limits the check to a part of the page; `screenshot` names the
 * screenshots kept with the results, one per scheme. */
export async function expectAccessibleInBothSchemes(
	page: Page,
	options: { include?: string; screenshot?: string } = {},
): Promise<void> {
	for (const colorScheme of ["light", "dark"] as const) {
		await page.emulateMedia({ colorScheme });
		await page.evaluate(() => document.fonts.ready);
		await settled(page);
		if (options.screenshot)
			await page.screenshot({
				path: test
					.info()
					.outputPath(`${options.screenshot}-${colorScheme}.png`),
			});
		let axe = new AxeBuilder({ page }).withTags(WCAG_TAGS);
		if (options.include) axe = axe.include(options.include);
		const results = await axe.analyze();
		expect(results.violations, `${colorScheme} scheme`).toEqual([]);
	}
}
