import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import { settled } from "./settled";
import { serveStatus } from "./status";

// The app targets WCAG 2.2 AA.
const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

const DESKTOP = { width: 1280, height: 800 };
const PHONE = { width: 412, height: 800 };
const SECTIONS = { reading: "Reading" };

async function open(page: Page, path: string) {
	await serveStatus(page, { time_zone: "Europe/Paris" });
	await page.goto(path);
	await expect(page.getByRole("main")).toBeVisible();
}

function menu(page: Page) {
	return page.getByRole("navigation", { name: "Settings sections" });
}

function section(page: Page, name: string) {
	return page.getByRole("region", { name });
}

async function expectNoViolations(page: Page) {
	await page.evaluate(() => document.fonts.ready);
	await settled(page);
	const results = await new AxeBuilder({ page }).withTags(WCAG_TAGS).analyze();
	expect(results.violations).toEqual([]);
}

for (const [layout, size] of Object.entries({
	desktop: DESKTOP,
	phone: PHONE,
})) {
	for (const colorScheme of ["light", "dark"] as const) {
		test(`Settings has no accessibility violations on the ${layout} (${colorScheme})`, async ({
			page,
		}) => {
			await page.setViewportSize(size);
			await page.emulateMedia({ colorScheme });
			await open(page, "/settings");
			await expect(menu(page)).toBeVisible();
			await expectNoViolations(page);
			for (const [hash, name] of Object.entries(SECTIONS)) {
				await page.goto(`/settings#${hash}`);
				await expect(section(page, name)).toBeVisible();
				await expectNoViolations(page);
			}
		});
	}
}

test("a wide screen shows the menu beside Reading, with the time zone", async ({
	page,
}) => {
	await page.setViewportSize(DESKTOP);
	await open(page, "/settings");
	await expect(page).toHaveTitle("Settings · Feedora");
	await expect(menu(page).getByRole("link")).toHaveText(
		Object.values(SECTIONS),
	);
	await expect(
		menu(page).getByRole("link", { name: "Reading" }),
	).toHaveAttribute("aria-current", "page");
	await expect(section(page, "Reading")).toContainText("Time zone");
	await expect(section(page, "Reading")).toContainText("Europe/Paris");
	await expect(page.getByRole("button", { name: "All settings" })).toBeHidden();
});

test("a phone shows the menu, then the section in its place", async ({
	page,
}) => {
	await page.setViewportSize(PHONE);
	await open(page, "/settings");
	await expect(menu(page)).toBeVisible();
	await expect(section(page, "Reading")).toBeHidden();
	await expect(menu(page).locator("[aria-current]")).toHaveCount(0);

	await menu(page).getByRole("link", { name: "Reading" }).click();
	await expect(page).toHaveURL("/settings#reading");
	await expect(menu(page)).toBeHidden();
	await expect(
		page.getByRole("heading", { name: "Reading", level: 2 }),
	).toBeFocused();
	await expect(section(page, "Reading")).toContainText("Europe/Paris");
	await expect(page.getByRole("button", { name: "Show sidebar" })).toBeHidden();

	await page.getByRole("button", { name: "All settings" }).click();
	await expect(page).toHaveURL("/settings");
	await expect(menu(page).getByRole("link", { name: "Reading" })).toBeFocused();
	await expect(
		page.getByRole("button", { name: "Show sidebar" }),
	).toBeVisible();
});

test("an unknown section shows the first one on a wide screen", async ({
	page,
}) => {
	await page.setViewportSize(DESKTOP);
	await open(page, "/settings#nothing");
	await expect(section(page, "Reading")).toBeVisible();
});
