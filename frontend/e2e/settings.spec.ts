import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import type { Settings } from "../src/lib/apiTypes";
import { settled } from "./settled";
import { DEFAULT_SETTINGS, serveStatus } from "./status";

// The app targets WCAG 2.2 AA.
const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

const DESKTOP = { width: 1280, height: 800 };
const PHONE = { width: 412, height: 800 };
const SECTIONS = {
	reading: "Reading",
	sources: "Sources & filters",
	appearance: "Appearance",
	account: "Account",
};

/** Serves the settings as a server would keep them, and records each change;
    `failing` answers changes with a server error instead. */
async function serveSettings(page: Page, { failing = false } = {}) {
	let settings: Settings = { ...DEFAULT_SETTINGS };
	const changes: Partial<Settings>[] = [];
	await page.route("/api/settings", async (route) => {
		const request = route.request();
		if (request.method() === "PATCH") {
			const change = request.postDataJSON();
			changes.push(change);
			if (failing) {
				return route.fulfill({
					status: 500,
					contentType: "application/problem+json",
					json: { code: "internal_error", detail: "Internal error" },
				});
			}
			settings = { ...settings, ...change };
		}
		return route.fulfill({ json: settings });
	});
	return changes;
}

async function open(page: Page, path: string, { failing = false } = {}) {
	await serveStatus(page, { time_zone: "Europe/Paris" });
	const changes = await serveSettings(page, { failing });
	await page.route("/api/account", (route) =>
		route.fulfill({ json: { username: "Reader" } }),
	);
	await page.goto(path);
	await expect(page.getByRole("main")).toBeVisible();
	return changes;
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
	await expect(menu(page).getByRole("link")).toHaveText([
		"Reading",
		"Sources & filters",
		"Appearance",
		"Account",
		"Danger zone",
	]);
	await expect(
		menu(page).getByRole("link", { name: "Reading" }),
	).toHaveAttribute("aria-current", "page");
	await expect(section(page, "Reading")).toContainText("Time zone");
	await expect(section(page, "Reading")).toContainText("Europe/Paris");

	await menu(page).getByRole("link", { name: "Appearance" }).click();
	await expect(page).toHaveURL("/settings#appearance");
	await expect(section(page, "Appearance")).toBeVisible();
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

	await menu(page).getByRole("link", { name: "Appearance" }).click();
	await expect(menu(page)).toBeHidden();
	await expect(
		page.getByRole("heading", { name: "Appearance", level: 2 }),
	).toBeFocused();
	await expect(page.getByText("Reader text size")).toBeVisible();
	await expect(page.getByRole("button", { name: "Show sidebar" })).toBeHidden();

	await page.getByRole("button", { name: "All settings" }).click();
	await expect(page).toHaveURL("/settings");
	// Behind the menu, the first section isn't rendered: it would slow the
	// page's load.
	await expect(page.getByText("Time zone")).toHaveCount(0);
	await expect(
		menu(page).getByRole("link", { name: "Appearance" }),
	).toBeFocused();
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

test("the theme and reader size apply at once and on the next start", async ({
	page,
}) => {
	await page.setViewportSize(DESKTOP);
	const changes = await open(page, "/settings#appearance");
	const html = page.locator("html");
	const theme = page.getByRole("radiogroup", { name: "Theme" });
	await theme.getByRole("radio", { name: "Dark" }).click();
	await expect(html).toHaveAttribute("data-theme", "dark");
	await expect(page.getByText("Saved", { exact: true })).toBeVisible();
	await expect(
		page.locator('meta[name="theme-color"][data-scheme="dark"]'),
	).toHaveAttribute("media", "all");

	const size = page.getByRole("radiogroup", { name: "Reader text size" });
	await size.getByRole("radio", { name: "Large" }).click();
	await expect(html).toHaveAttribute("data-reader-size", "l");
	expect(
		await html.evaluate((root) =>
			getComputedStyle(root).getPropertyValue("--reader-size"),
		),
	).toBe("1.1875rem");
	expect(changes).toEqual([{ theme: "dark" }, { reader_size: "l" }]);

	// The next start applies them before the settings load.
	await page.route("/api/settings", () => {});
	await page.goto("/");
	await expect(html).toHaveAttribute("data-theme", "dark");
	await expect(html).toHaveAttribute("data-reader-size", "l");
});

test("System follows the device again", async ({ page }) => {
	await page.setViewportSize(DESKTOP);
	await open(page, "/settings#appearance");
	const theme = page.getByRole("radiogroup", { name: "Theme" });
	await theme.getByRole("radio", { name: "Light" }).click();
	await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
	await theme.getByRole("radio", { name: "System" }).click();
	await expect(page.locator("html")).not.toHaveAttribute("data-theme");
	await expect(
		page.locator('meta[name="theme-color"][data-scheme="light"]'),
	).toHaveAttribute("media", "(prefers-color-scheme: light)");
});

test("the fetch interval saves at once", async ({ page }) => {
	await page.setViewportSize(DESKTOP);
	const changes = await open(page, "/settings#sources");
	const interval = page.getByRole("button", { name: /Fetch interval/ });
	await expect(interval).toContainText("30 min");
	await interval.click();
	await page.getByRole("option", { name: "1 h", exact: true }).click();
	await expect(interval).toContainText("1 h");
	await expect(page.getByText("Saved", { exact: true })).toBeVisible();
	expect(changes).toEqual([{ fetch_interval_minutes: 60 }]);
});

test("a change the server refuses is undone and reported", async ({ page }) => {
	await page.setViewportSize(DESKTOP);
	await open(page, "/settings#appearance", { failing: true });
	const size = page.getByRole("radiogroup", { name: "Reader text size" });
	await size.getByRole("radio", { name: "Small" }).click();
	await expect(page.getByRole("alertdialog")).toContainText(
		"Couldn't save the setting.",
	);
	await expect(size.getByRole("radio", { name: "Medium" })).toBeChecked();
	await expect(page.locator("html")).toHaveAttribute("data-reader-size", "m");
});

test("a refused change leaves a later one in place", async ({ page }) => {
	await page.setViewportSize(DESKTOP);
	await serveStatus(page);
	let settings: Settings = { ...DEFAULT_SETTINGS };
	let refuse: () => void = () => {};
	await page.route("/api/settings", async (route) => {
		const request = route.request();
		if (request.method() !== "PATCH") return route.fulfill({ json: settings });
		const change = request.postDataJSON();
		if ("theme" in change) {
			// Refused once the size change has been shown.
			await new Promise<void>((resolve) => {
				refuse = resolve;
			});
			return route.fulfill({
				status: 500,
				contentType: "application/problem+json",
				json: { code: "internal_error", detail: "Internal error" },
			});
		}
		settings = { ...settings, ...change };
		return route.fulfill({ json: settings });
	});
	await page.goto("/settings#appearance");
	const html = page.locator("html");
	await page
		.getByRole("radiogroup", { name: "Theme" })
		.getByRole("radio", { name: "Dark" })
		.click();
	await page
		.getByRole("radiogroup", { name: "Reader text size" })
		.getByRole("radio", { name: "Large" })
		.click();
	await expect(html).toHaveAttribute("data-reader-size", "l");
	// Recorded as it happens: the size never goes back to medium.
	await html.evaluate((root) => {
		new MutationObserver(() => {
			if (root.dataset.readerSize !== "l") root.dataset.wentBack = "";
		}).observe(root, { attributes: true });
	});
	refuse();
	await expect(page.getByRole("alertdialog")).toContainText(
		"Couldn't save the setting.",
	);
	await expect(html).not.toHaveAttribute("data-theme");
	await expect(html).toHaveAttribute("data-reader-size", "l");
	await expect(html).not.toHaveAttribute("data-went-back");
});
