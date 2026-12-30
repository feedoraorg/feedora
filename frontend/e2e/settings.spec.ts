// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import type { Settings } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { goOffline, goOnline } from "./offline";
import { DEFAULT_SETTINGS, serveStatus } from "./status";

const DESKTOP = { width: 1280, height: 800 };
const PHONE = { width: 412, height: 800 };
const SECTIONS = {
	sources: "Fetching & filters",
	audio: "Audio",
	appearance: "Appearance & language",
	account: "Account & sign-ins",
	data: "Data",
};

/** Serves the settings as a server would keep them, from `settings` over the
    defaults, and records each change; `failing` answers changes with a server
    error instead. */
async function serveSettings(
	page: Page,
	{ failing = false, settings: stored = {} as Partial<Settings> } = {},
) {
	let settings: Settings = { ...DEFAULT_SETTINGS, ...stored };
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

async function open(
	page: Page,
	path: string,
	{ failing = false, settings = {} as Partial<Settings> } = {},
) {
	await serveStatus(page, { time_zone: "Europe/Paris" });
	const changes = await serveSettings(page, { failing, settings });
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
	return page.getByRole("region", { name, exact: true });
}

for (const [layout, size] of Object.entries({
	desktop: DESKTOP,
	phone: PHONE,
})) {
	test(`Settings has no accessibility violations on the ${layout}`, async ({
		page,
		isMobile,
	}) => {
		// Checked on its device: a desktop has a mouse, a phone a touch screen.
		test.skip(isMobile === (layout === "desktop"), "checked on its device");
		await page.setViewportSize(size);
		await open(page, "/settings");
		await expect(menu(page)).toBeVisible();
		await expectAccessibleInBothSchemes(page);
		for (const [hash, name] of Object.entries(SECTIONS)) {
			await page.goto(`/settings#${hash}`);
			await expect(section(page, name)).toBeVisible();
			await expectAccessibleInBothSchemes(page);
		}
	});
}

test("a wide screen shows the menu beside the first section", async ({
	page,
}) => {
	await page.setViewportSize(DESKTOP);
	await open(page, "/settings");
	await expect(page).toHaveTitle("Settings · Feedora");
	await expect(menu(page).getByRole("link")).toHaveText([
		"Fetching & filters",
		"AI",
		"Audio",
		"Appearance & language",
		"Account & sign-ins",
		"Data",
	]);
	await expect(
		menu(page).getByRole("link", { name: "Fetching & filters" }),
	).toHaveAttribute("aria-current", "page");
	await expect(section(page, "Fetching & filters")).toContainText(
		"Fetch interval",
	);

	await menu(page).getByRole("link", { name: "Appearance & language" }).click();
	await expect(page).toHaveURL("/settings#appearance");
	await expect(section(page, "Appearance & language")).toBeVisible();
	await expect(page.getByRole("button", { name: "All settings" })).toBeHidden();

	// Another section takes its place: Back leaves Settings.
	await menu(page).getByRole("link", { name: "Audio" }).click();
	await expect(page).toHaveURL("/settings#audio");
	await page.goBack();
	await expect(page).not.toHaveURL(/\/settings/);
});

test("a wide window keeps the menu at the start and centers the section beside it", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, "a wide window");
	await page.setViewportSize({ width: 1920, height: 1000 });
	await open(page, "/settings#data");
	const main = await page.getByRole("main").evaluate((element) => {
		const box = element.getBoundingClientRect();
		return { left: box.left, right: box.left + element.clientWidth };
	});
	const nav = await menu(page).boundingBox();
	const content = await section(page, "Data").boundingBox();
	if (!nav || !content) throw new Error("not laid out");
	// The menu where it is on a laptop, after the page's padding.
	expect(nav.x - main.left).toBe(32);
	// As much room on each side of the section, no wider than on a laptop.
	const before = content.x - (nav.x + nav.width);
	const after = main.right - (content.x + content.width);
	expect(Math.abs(before - after)).toBeLessThanOrEqual(1);
	expect(before).toBeGreaterThan(200);
	expect(content.width).toBe(960);
	// The menu is as wide as its longest name: each one fits on one line.
	const heights = await menu(page)
		.getByRole("link")
		.evaluateAll((links) => links.map((link) => link.clientHeight));
	expect(new Set(heights).size).toBe(1);
	// Its descriptions keep to about 100 characters a line (90ch), not the
	// whole 960 px column.
	const help = await section(page, "Data")
		.getByText(/How long you read/)
		.boundingBox();
	expect(help?.width).toBeLessThan(780);
});

test("a phone shows the menu, then the section in its place", async ({
	page,
}) => {
	await page.setViewportSize(PHONE);
	await open(page, "/settings");
	await expect(menu(page)).toBeVisible();
	await expect(section(page, "Fetching & filters")).toBeHidden();
	await expect(menu(page).locator("[aria-current]")).toHaveCount(0);

	await menu(page).getByRole("link", { name: "Appearance & language" }).click();
	await expect(menu(page)).toBeHidden();
	await expect(
		page.getByRole("heading", { name: "Appearance & language", level: 2 }),
	).toBeFocused();
	await expect(page.getByText("Reader text size")).toBeVisible();
	await expect(page.getByRole("button", { name: "Show sidebar" })).toBeHidden();

	await page.getByRole("button", { name: "All settings" }).click();
	await expect(page).toHaveURL("/settings");
	// Behind the menu, the first section isn't rendered: it would slow the
	// page's load.
	await expect(page.getByText("Fetch interval")).toHaveCount(0);
	await expect(
		menu(page).getByRole("link", { name: "Appearance & language" }),
	).toBeFocused();
	await expect(
		page.getByRole("button", { name: "Show sidebar" }),
	).toBeVisible();

	// The arrow went Back: Back now leaves Settings, not into the section.
	await page.goBack();
	await expect(page).not.toHaveURL(/\/settings/);
});

for (const [layout, size] of Object.entries({
	desktop: DESKTOP,
	phone: PHONE,
})) {
	test(`a group's address opens its section, scrolled to the group, on the ${layout}`, async ({
		page,
	}) => {
		await page.setViewportSize({ ...size, height: 500 });
		await open(page, "/settings#danger");
		await expect(
			page.getByRole("heading", { name: "Data", level: 2 }),
		).toBeVisible();
		if (layout === "desktop") {
			await expect(
				menu(page).getByRole("link", { name: "Data" }),
			).toHaveAttribute("aria-current", "page");
		}
		// Under the header, with the groups before it scrolled away.
		const zone = section(page, "Danger zone");
		await expect(zone).toBeInViewport({ ratio: 1 });
		await expect(section(page, "Recommendations")).not.toBeInViewport({
			ratio: 1,
		});
		await expect(zone.getByRole("button")).toHaveText(["Delete…", "Reset…"]);
	});
}

test("the sections of before open the group that took their place", async ({
	page,
}) => {
	await page.setViewportSize(DESKTOP);
	await open(page, "/settings#reading");
	await expect(
		section(page, "Recommendations").getByRole("switch", {
			name: "Use reading activity for recommendations",
		}),
	).toBeVisible();
	await page.goto("/settings#language");
	await expect(
		section(page, "Language and region").getByRole("button", {
			name: /Interface language/,
		}),
	).toBeVisible();
	await expect(
		menu(page).getByRole("link", { name: "Appearance & language" }),
	).toHaveAttribute("aria-current", "page");
});

test("a section's name, its groups' names and their rows read in three steps", async ({
	page,
}) => {
	await page.setViewportSize(DESKTOP);
	await open(page, "/settings#data");
	const style = (locator: ReturnType<Page["locator"]>) =>
		locator.evaluate((element) => {
			const { fontSize, fontWeight, color, textTransform } =
				getComputedStyle(element);
			return {
				size: Number.parseFloat(fontSize),
				weight: Number(fontWeight),
				color,
				textTransform,
			};
		});
	const sectionName = await style(
		page.getByRole("heading", { name: "Data", level: 2 }),
	);
	const storage = section(page, "Storage");
	const groupName = await style(
		storage.getByRole("heading", { name: "Storage" }),
	);
	const rowLabel = await style(storage.getByText("Keep article text").first());
	expect(sectionName.size).toBeGreaterThan(groupName.size);
	expect(groupName.size).toBeGreaterThan(rowLabel.size);
	expect(groupName.weight).toBeGreaterThan(rowLabel.weight);
	// In the text color, as the rows, not a grey uppercase label.
	expect(groupName.color).toBe(rowLabel.color);
	expect(groupName.textTransform).toBe("none");

	// The card has a surface of its own, unlike the page.
	const card = storage.locator(":scope > div");
	const pageBackground = await page
		.locator("body")
		.evaluate((body) => getComputedStyle(body).backgroundColor);
	await expect(card).not.toHaveCSS("background-color", pageBackground);

	// The Danger zone's name and card edge are red, as its buttons' text.
	const zone = section(page, "Danger zone");
	const red = await zone
		.getByRole("button", { name: "Reset Feedora" })
		.evaluate((button) => getComputedStyle(button).color);
	await expect(zone.getByRole("heading", { name: "Danger zone" })).toHaveCSS(
		"color",
		red,
	);
	await expect(zone.locator(":scope > div")).toHaveCSS("border-top-color", red);
	await expect(card).not.toHaveCSS("border-top-color", red);
});

test("Article pictures is one switch for the account, on by default", async ({
	page,
}) => {
	await page.setViewportSize(DESKTOP);
	const changes = await open(page, "/settings#appearance");
	const pictures = page.getByRole("switch", { name: "Article pictures" });
	await expect(pictures).toBeChecked();
	await pictures.press("Space");
	await expect(pictures).not.toBeChecked();
	await expect(page.getByText("Saved", { exact: true })).toBeVisible();
	await expect.poll(() => changes).toEqual([{ article_pictures: false }]);

	// A stored choice shows as it is.
	await open(page, "/settings#appearance", {
		settings: { article_pictures: false },
	});
	await expect(pictures).not.toBeChecked();
});

test("an unknown section shows the first one on a wide screen", async ({
	page,
}) => {
	await page.setViewportSize(DESKTOP);
	await open(page, "/settings#nothing");
	await expect(section(page, "Fetching & filters")).toBeVisible();
});

test("the theme and reader size apply at once, in every tab and on the next start", async ({
	page,
}) => {
	await page.setViewportSize(DESKTOP);
	const changes = await open(page, "/settings#appearance");
	const other = await page.context().newPage();
	await serveStatus(other);
	await other.goto("/");
	const html = page.locator("html");
	const theme = page.getByRole("radiogroup", { name: "Theme" });
	await theme.getByRole("radio", { name: "Dark" }).click();
	await expect(html).toHaveAttribute("data-theme", "dark");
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
	).toBe("1.25rem");
	// Kept on this device only: the server isn't asked.
	expect(changes).toEqual([]);
	expect(
		await page.evaluate(() => localStorage.getItem("feedora.appearance")),
	).toBe('{"theme":"dark","reader_size":"l"}');
	// Another tab of this device follows.
	await expect(other.locator("html")).toHaveAttribute("data-theme", "dark");
	await expect(other.locator("html")).toHaveAttribute("data-reader-size", "l");
	await other.close();

	// The next start applies them before anything loads.
	await page.route("/api/settings", () => {});
	await page.goto("/");
	await expect(html).toHaveAttribute("data-theme", "dark");
	await expect(html).toHaveAttribute("data-reader-size", "l");
});

test.describe("in a French browser", () => {
	test.use({ locale: "fr-FR" });
	// An English interface, chosen: Automatic would be French.
	const ENGLISH = { settings: { interface_language: "en" } } as const;

	test("the interface is French until English is chosen, which reloads it", async ({
		page,
	}) => {
		await page.setViewportSize(DESKTOP);
		// Automatic's choice here is saved already.
		const changes = await open(page, "/settings#language", {
			settings: { automatic_language: "fr" },
		});
		await expect(page.locator("html")).toHaveAttribute("lang", "fr");
		await expect(
			page.getByRole("heading", { name: "Langue et région", level: 3 }),
		).toBeVisible();
		const language = page.getByRole("button", {
			name: /Langue de l’interface/,
		});
		await expect(language).toContainText("Automatique (Français)");

		await language.click();
		await page.getByRole("option", { name: "English", exact: true }).click();
		await expect(
			page.getByRole("heading", { name: "Language and region", level: 3 }),
		).toBeVisible();
		await expect(page.locator("html")).toHaveAttribute("lang", "en");
		expect(changes).toEqual([{ interface_language: "en" }]);
	});

	test("Language and region shows what Automatic chose, and the time zone", async ({
		page,
	}) => {
		await page.clock.setFixedTime(new Date("2026-11-10T09:36:00Z"));
		await page.setViewportSize(DESKTOP);
		await open(page, "/settings#language", ENGLISH);
		const language = section(page, "Language and region");
		await expect(page.locator("html")).toHaveAttribute("lang", "en");
		await expect(
			page.getByRole("button", { name: /Interface language/ }),
		).toContainText("English");
		await expect(
			page.getByRole("button", { name: /Regional format/ }),
		).toContainText("Automatic (France)");
		await expect(
			page.getByRole("button", { name: /Time format/ }),
		).toContainText("Automatic (24-hour)");
		await expect(language).toContainText("Europe/Paris");
		// French separators: a narrow no-break space and a comma.
		await expect(page.getByTestId("locale-preview")).toHaveText(
			"10 Nov 2026, 10:36 · 1\u202f234,5",
		);
	});

	test("the time zone is chosen here, unless TZ sets it", async ({ page }) => {
		await page.clock.setFixedTime(new Date("2026-11-10T09:36:00Z"));
		await page.setViewportSize(DESKTOP);
		const changes = await open(page, "/settings#language", ENGLISH);
		const zone = page.getByRole("button", { name: /Time zone/ });
		await expect(zone).toContainText("Europe/Paris");
		await expect(
			page.getByText("Schedules and dates follow it", { exact: false }),
		).toBeVisible();

		await zone.click();
		await page.getByRole("option", { name: "Asia/Tokyo", exact: true }).click();
		await expect(zone).toContainText("Asia/Tokyo");
		await expect(page.getByTestId("locale-preview")).toHaveText(
			"10 Nov 2026, 18:36 · 1\u202f234,5",
		);
		expect(changes).toEqual([{ time_zone: "Asia/Tokyo" }]);

		// A container started with TZ.
		await page.unrouteAll({ behavior: "ignoreErrors" });
		await serveStatus(page, {
			time_zone: "Europe/Paris",
			time_zone_from_env: true,
		});
		await serveSettings(page, {
			settings: { ...ENGLISH.settings, time_zone: "Asia/Tokyo" },
		});
		await page.reload();
		await expect(zone).toContainText("Europe/Paris");
		await expect(zone).toBeDisabled();
		await expect(
			page.getByText("Set by the TZ environment variable of the container."),
		).toBeVisible();
	});

	test("a regional and time format apply at once and on the next start", async ({
		page,
	}) => {
		await page.clock.setFixedTime(new Date("2026-11-10T09:36:00Z"));
		await page.setViewportSize(DESKTOP);
		const changes = await open(page, "/settings#language", ENGLISH);
		const preview = page.getByTestId("locale-preview");

		await page.getByRole("button", { name: /Regional format/ }).click();
		await page
			.getByRole("option", { name: "United States", exact: true })
			.click();
		// The region's own time format, not the browser's.
		await expect(preview).toHaveText("Nov 10, 2026, 10:36 AM · 1,234.5");
		await expect(page.getByText("Saved", { exact: true })).toBeVisible();

		await page.getByRole("button", { name: /Time format/ }).click();
		await page.getByRole("option", { name: "24-hour", exact: true }).click();
		await expect(preview).toHaveText("Nov 10, 2026, 10:36 · 1,234.5");
		expect(changes).toEqual([{ region: "US" }, { hour_cycle: "h23" }]);

		// The next start uses them before the settings load.
		await page.route("/api/settings", () => {});
		await page.goto("/settings#language");
		await expect(
			page.getByRole("heading", { name: "Language and region", level: 3 }),
		).toBeVisible();
		expect(
			await page.evaluate(() => localStorage.getItem("feedora.locale")),
		).toBe('{"region":"US","hour_cycle":"h23"}');
	});
});

test("List rows and Layout are kept on this device, not in the account", async ({
	page,
}) => {
	await page.setViewportSize(DESKTOP);
	const changes = await open(page, "/settings#appearance");
	const density = page.getByRole("radiogroup", { name: "List rows" });
	await expect(
		density.getByRole("radio", { name: "Comfortable" }),
	).toBeChecked();
	await density.getByRole("radio", { name: "Compact" }).click();
	expect(
		await page.evaluate(() => localStorage.getItem("feedora.compact")),
	).toBe("1");
	await page.reload();
	await expect(density.getByRole("radio", { name: "Compact" })).toBeChecked();
	await density.getByRole("radio", { name: "Comfortable" }).click();
	expect(
		await page.evaluate(() => localStorage.getItem("feedora.compact")),
	).toBeNull();

	// The layout follows the room it has: there is nothing to choose.
	await expect(page.getByRole("radiogroup", { name: "Layout" })).toHaveCount(0);
	expect(changes).toEqual([]);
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

test("reading activity for recommendations turns off and on", async ({
	page,
}) => {
	await page.setViewportSize(DESKTOP);
	const changes = await open(page, "/settings#reading");
	const activity = page.getByRole("switch", {
		name: "Use reading activity for recommendations",
	});
	await expect(activity).toBeChecked();
	await activity.press("Space");
	await expect(activity).not.toBeChecked();
	await expect(page.getByText("Saved", { exact: true })).toBeVisible();
	await activity.press("Space");
	await expect(activity).toBeChecked();
	await expect
		.poll(() => changes)
		.toEqual([{ use_reading_activity: false }, { use_reading_activity: true }]);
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

test("a shorter Keep article text asks first, with what goes", async ({
	page,
}) => {
	await page.setViewportSize(DESKTOP);
	const changes = await open(page, "/settings#data", {
		settings: { keep_text_days: 730 },
	});
	const asked: string[] = [];
	const some = { articles: 1240, summaries: 35, translations: 3, chats: 1 };
	const none = { articles: 0, summaries: 0, translations: 0, chats: 0 };
	await page.route("/api/settings/text-removal?*", (route) => {
		asked.push(new URL(route.request().url()).search);
		return route.fulfill({
			json: asked.length === 1 ? some : none,
		});
	});
	const keep = page.getByRole("button", { name: /Keep article text/ });
	await expect(keep).toContainText("2 years");

	// Longer saves at once.
	await keep.click();
	await page.getByRole("option", { name: "Forever" }).click();
	await expect(keep).toContainText("Forever");
	await expect.poll(() => changes).toEqual([{ keep_text_days: 0 }]);

	// Shorter asks; Cancel keeps the period.
	await keep.click();
	await page.getByRole("option", { name: "1 year" }).click();
	const dialog = page.getByRole("alertdialog", {
		name: "Remove old article text?",
	});
	await expect(dialog).toHaveAccessibleDescription(
		/^Tonight, 1,240 articles lose their text, with 35 summaries, 3 translations and 1 chat\./,
	);
	await dialog.getByRole("button", { name: "Cancel" }).click();
	await expect(dialog).toBeHidden();
	await expect(keep).toContainText("Forever");
	expect(changes).toHaveLength(1);

	await keep.click();
	await page.getByRole("option", { name: "6 months" }).click();
	await expect(dialog).toHaveAccessibleDescription(
		"No article loses its text tonight.",
	);
	await dialog.getByRole("button", { name: "Keep 6 months" }).click();
	await expect(keep).toContainText("6 months");
	await expect.poll(() => changes.at(-1)).toEqual({ keep_text_days: 182 });
	expect(asked).toEqual(["?days=365", "?days=182"]);
});

test("Keep audio files asks with the count before deleting", async ({
	page,
}) => {
	await page.setViewportSize(DESKTOP);
	const changes = await open(page, "/settings#audio");
	const asked: string[] = [];
	await page.route("/api/settings/audio-removal?*", (route) => {
		const search = new URL(route.request().url()).search;
		asked.push(search);
		return route.fulfill({
			json: { files: search === "?days=7" ? 12 : 0 },
		});
	});
	const keep = page.getByRole("button", { name: /Keep audio files/ });
	await expect(keep).toContainText("1 month");
	await expectAccessibleInBothSchemes(page, { screenshot: "settings-audio" });

	// Longer saves at once.
	await keep.click();
	await page.getByRole("option", { name: "Forever" }).click();
	await expect.poll(() => changes).toEqual([{ audio_keep_days: 0 }]);

	// Shorter asks with the count; Cancel keeps the period.
	await keep.click();
	await page.getByRole("option", { name: "1 year" }).click();
	const dialog = page.getByRole("alertdialog", {
		name: "Delete old audio files?",
	});
	await expect(dialog).toHaveAccessibleDescription(
		/No audio file is deleted now\./,
	);
	await dialog.getByRole("button", { name: "Cancel" }).click();
	await expect(keep).toContainText("Forever");

	await keep.click();
	await page.getByRole("option", { name: "1 week" }).click();
	await expect(dialog).toContainText(
		"12 audio digests lose their MP3 now. Their transcripts stay",
	);
	await dialog.getByRole("button", { name: "Keep 1 week" }).click();
	await expect(keep).toContainText("1 week");
	await expect.poll(() => changes.at(-1)).toEqual({ audio_keep_days: 7 });
	expect(asked).toEqual(["?days=365", "?days=7"]);
});

test("a change the server refuses is undone and reported", async ({ page }) => {
	await page.setViewportSize(DESKTOP);
	await open(page, "/settings#appearance", { failing: true });
	const pictures = page.getByRole("switch", { name: "Article pictures" });
	await pictures.press("Space");
	await expect(page.getByRole("alertdialog")).toContainText(
		"Couldn't save the setting.",
	);
	await expect(pictures).toBeChecked();
});

test("a change made offline is undone at once, and never sent", async ({
	page,
}) => {
	await page.setViewportSize(DESKTOP);
	const changes = await open(page, "/settings#appearance");
	const pictures = page.getByRole("switch", { name: "Article pictures" });
	await expect(pictures).toBeChecked();
	await goOffline(page);
	await pictures.press("Space");
	await expect(page.getByText("Can't reach Feedora")).toBeVisible();
	await expect(pictures).toBeChecked();

	await goOnline(page);
	await expect(pictures).toBeChecked();
	expect(changes).toEqual([]);
});

test("quick changes to one setting are saved one at a time, the last one last", async ({
	page,
}) => {
	await page.setViewportSize(DESKTOP);
	await serveStatus(page);
	let settings: Settings = { ...DEFAULT_SETTINGS };
	const sent: boolean[] = [];
	let answer: () => void = () => {};
	await page.route("/api/settings", async (route) => {
		const request = route.request();
		if (request.method() !== "PATCH") return route.fulfill({ json: settings });
		const change = request.postDataJSON();
		sent.push(change.article_pictures);
		if (sent.length === 1)
			await new Promise<void>((resolve) => {
				answer = resolve;
			});
		settings = { ...settings, ...change };
		return route.fulfill({ json: settings });
	});
	await page.goto("/settings#appearance");
	const pictures = page.getByRole("switch", { name: "Article pictures" });
	await pictures.press("Space");
	await expect(pictures).not.toBeChecked();
	await pictures.press("Space");
	await expect(pictures).toBeChecked();
	await expect.poll(() => sent).toEqual([false]);
	answer();
	await expect.poll(() => sent).toEqual([false, true]);
	await expect(pictures).toBeChecked();
	expect(settings.article_pictures).toBe(true);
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
		if ("article_pictures" in change) {
			// Refused once the time format change has been shown.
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
	const pictures = page.getByRole("switch", { name: "Article pictures" });
	await pictures.press("Space");
	const format = page.getByRole("button", { name: /Time format/ });
	await format.click();
	await page.getByRole("option", { name: "24-hour", exact: true }).click();
	await expect(format).toContainText("24-hour");
	refuse();
	await expect(page.getByRole("alertdialog")).toContainText(
		"Couldn't save the setting.",
	);
	await expect(pictures).toBeChecked();
	await expect(format).toContainText("24-hour");
});
