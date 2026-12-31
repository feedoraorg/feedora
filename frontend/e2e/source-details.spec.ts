// SPDX-License-Identifier: AGPL-3.0-only

import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import type { Source, SourceChange } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { listAction } from "./listActions";
import { settled } from "./settled";
import { DEFAULT_SETTINGS, serveStatus } from "./status";

// The app targets WCAG 2.2 AA.
const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

const DAY = 24 * 60 * 60 * 1000;

function source(fields: Partial<Source> = {}): Source {
	return {
		id: 2,
		kind: "rss",
		url: "https://***@feedora.example.com/feed?token=***",
		title: "Le Monde",
		feed_title: "Le Monde - Actualités",
		custom_title: "Le Monde",
		text_from: "page",
		status: "active",
		unread: 0,
		error_since: null,
		last_error: null,
		last_new_at: new Date(Date.now() - 3 * DAY - 60_000).toISOString(),
		fetched: true,
		icon_url: null,
		rules: null,
		text_choice: true,
		category_id: null,
		in_stream: true,
		auto_summaries: false,
		turned_off: false,
		login_refused: false,
		...fields,
	};
}

/** Serves the source and answers its changes as the backend does; records
    the requests. */
async function serveSource(page: Page, initial: Source) {
	let current = initial;
	let deleted = false;
	const sources = () => (deleted ? [] : [current]);
	const requests: string[] = [];
	const changes: SourceChange[] = [];
	await serveStatus(page, {}, sources());
	await page.route("/api/sources", (route) =>
		route.fulfill({ json: sources() }),
	);
	await page.route("/api/sources/2", (route) => {
		const method = route.request().method();
		requests.push(method);
		if (method === "DELETE") {
			deleted = true;
			return route.fulfill({ status: 204 });
		}
		const change: SourceChange = route.request().postDataJSON();
		changes.push(change);
		current = {
			...current,
			...(change.custom_title !== undefined && {
				custom_title: change.custom_title || null,
				title: change.custom_title || current.feed_title,
			}),
			...(change.text_from && { text_from: change.text_from }),
			...(change.paused !== undefined && {
				status: change.paused ? "paused" : "active",
			}),
			// A new URL makes a gone source active, with no errors.
			...(change.url && {
				url: change.url,
				status: current.status === "gone" ? "active" : current.status,
				error_since: null,
				last_error: null,
			}),
		};
		return route.fulfill({ json: current });
	});
	await page.route("/api/sources/2/fetch", (route) => {
		requests.push("fetch");
		return route.fulfill({ status: 204 });
	});
	await page.route("/api/sources/stats", (route) =>
		route.fulfill({
			json: [
				{
					id: 2,
					arrived: 84,
					hidden: 6,
					opened: 21,
					read_seconds: 6000,
					liked: 4,
					disliked: 1,
					starred: 2,
				},
			],
		}),
	);
	await page.route("/api/sources/2/delete-preview", (route) =>
		route.fulfill({
			json: {
				articles: 312,
				starred: 4,
				highlights: 3,
				searches: ["Rail"],
				feeds: 1,
			},
		}),
	);
	const previewed: unknown[] = [];
	await page.route("/api/sources/preview", (route) => {
		const asked = route.request().postDataJSON();
		previewed.push(asked);
		return route.fulfill({
			json: {
				source: {
					kind: "rss",
					url: asked.url,
					title: "Le Monde",
					icon_url: null,
					rules: null,
					category_id: null,
					in_stream: true,
					auto_summaries: false,
					default_icon: "rss",
					headlines: [],
				},
				feeds: [],
			},
		});
	});
	return { requests, changes, previewed };
}

async function openDetails(page: Page) {
	await page.goto("/source/2");
	await listAction(page, "Source details");
	await expect(page).toHaveURL("/sources/2");
	return page.getByRole("region", { name: "Source details" });
}

test("an empty source says what the filter rules hid", async ({ page }) => {
	await serveSource(page, source());
	await page.goto("/source/2");
	const list = page.getByRole("region", { name: "Articles" });
	await list.getByRole("button", { name: "Show all articles" }).click();
	await expect(list).toContainText("No articles yet.");
	await expect(list).toContainText(
		"Hidden by filter rules in the last 30 days: 6.",
	);
	await list.getByRole("link", { name: "Recently hidden" }).click();
	await expect(
		page.getByRole("region", { name: "Recently hidden" }),
	).toBeInViewport();
});

test("a source's ⋯ holds Mark all as read and Source details, no digest", async ({
	page,
}) => {
	await serveSource(page, source());
	await page.goto("/source/2");
	const list = page.getByRole("region", { name: "Articles" });
	await list.getByRole("button", { name: "List actions" }).click();
	await expect(page.getByRole("menuitem")).toHaveText([
		"Mark all as read",
		"Source details",
	]);
});

test("source details have no accessibility violations", async ({ page }) => {
	await serveSource(page, source());
	const dialog = await openDetails(page);
	await expect(dialog).toContainText("Last new article: 3 days ago");
	await expectAccessibleInBothSchemes(page);
});

test("source details keep their bar in view while the rest scrolls", async ({
	page,
}) => {
	await page.setViewportSize({ width: 1440, height: 600 });
	await serveSource(page, source());
	const dialog = await openDetails(page);
	await expect(dialog).toContainText("Last new article: 3 days ago");
	await expect(
		dialog.getByRole("button", { name: "All sources" }).locator("visible=true"),
	).toBeInViewport({ ratio: 1 });
	await expect(
		dialog.getByRole("button", { name: "Delete", exact: true }),
	).not.toBeInViewport();
});

test("source details rename, choose the article text and pause", async ({
	page,
}) => {
	const { changes } = await serveSource(page, source());
	const dialog = await openDetails(page);
	await expect(dialog).toContainText(
		"https://***@feedora.example.com/feed?token=***",
	);

	const name = dialog.getByRole("textbox", { name: "Name" });
	await expect(name).toHaveValue("Le Monde");
	await name.fill("  Monde  ");
	await name.press("Enter");
	// Leaving the field at once, before the answer, saves nothing more.
	await name.blur();
	await expect(dialog.getByRole("heading", { level: 2 })).toHaveText("Monde");

	await dialog.getByRole("radio", { name: "Feed" }).click();
	await expect(dialog.getByRole("radio", { name: "Feed" })).toBeChecked();

	await dialog.getByRole("button", { name: "Pause" }).click();
	await expect(dialog).toContainText("Paused: not fetched");
	await expect(
		dialog.getByRole("button", { name: "Fetch now" }),
	).toBeDisabled();
	await dialog.getByRole("button", { name: "Resume" }).click();
	await expect(dialog.getByRole("button", { name: "Fetch now" })).toBeEnabled();

	// Clearing the name returns to the feed's.
	await name.fill("");
	await name.blur();
	await expect(dialog.getByRole("heading", { level: 2 })).toHaveText(
		"Le Monde - Actualités",
	);
	expect(changes).toEqual([
		{ custom_title: "Monde" },
		{ text_from: "feed" },
		{ paused: true },
		{ paused: false },
		{ custom_title: "" },
	]);
	await dialog
		.getByRole("button", { name: "All sources" })
		.locator("visible=true")
		.click();
	await expect(page).toHaveURL("/sources");
});

test("source details show the rest when a part's code can't load", async ({
	page,
}) => {
	await page.route(/\/assets\/CategoryField-/, (route) => route.abort());
	await serveSource(page, source());
	const details = await openDetails(page);
	await expect(details.getByText("This page couldn't load.")).toBeVisible();
	await expect(details.getByRole("button", { name: "Pause" })).toBeVisible();
});

test("source details show the last 30 days", async ({ page }) => {
	await serveSource(page, source());
	const dialog = await openDetails(page);
	const figures = dialog.getByRole("region", { name: "Last 30 days" });
	await expect(figures).toContainText("New articles84 · about 20 a week");
	await expect(figures).toContainText("Hidden by filters6");
	await expect(figures.getByRole("link", { name: "6" })).toHaveAttribute(
		"href",
		"/settings#hidden",
	);
	await expect(figures).toContainText("Opened21 · 27%");
	await expect(figures).toContainText("Reading time1 h 40 min");
	await expect(figures).toContainText("Liked / disliked4 / 1");
	await expect(figures).toContainText("Starred2");
});

test("Saved pages counts pages saved, never hidden", async ({ page }) => {
	await serveSource(
		page,
		source({ kind: "pages", url: "feedora:pages", text_choice: false }),
	);
	const dialog = await openDetails(page);
	const figures = dialog.getByRole("region", { name: "Last 30 days" });
	await expect(figures).toContainText("Pages saved84 · about 20 a week");
	await expect(figures).not.toContainText("Hidden by filters");
});

test("a name typed when the details close is saved", async ({ page }) => {
	const { changes } = await serveSource(page, source());
	const dialog = await openDetails(page);
	await dialog.getByRole("textbox", { name: "Name" }).fill("Monde");
	await dialog
		.getByRole("button", { name: "All sources" })
		.locator("visible=true")
		.click();
	await expect(page).toHaveURL("/sources");
	await expect.poll(() => changes).toEqual([{ custom_title: "Monde" }]);
});

test("Fetch now asks for the source and says so", async ({ page }) => {
	const { requests } = await serveSource(page, source());
	const dialog = await openDetails(page);
	await dialog.getByRole("button", { name: "Fetch now" }).click();
	await expect(
		page.getByText("Checking Le Monde for new articles."),
	).toBeVisible();
	expect(requests).toEqual(["fetch"]);
});

test("a gone source can't be paused or fetched", async ({ page }) => {
	await serveSource(page, source({ status: "gone" }));
	const dialog = await openDetails(page);
	await expect(
		dialog.getByRole("button", { name: "Fetch now" }),
	).toBeDisabled();
	await expect(dialog.getByRole("button", { name: "Pause" })).toHaveCount(0);
});

test("Delete says what goes, then closes the details", async ({ page }) => {
	const { requests } = await serveSource(page, source());
	const dialog = await openDetails(page);
	await dialog.getByRole("button", { name: "Delete" }).click();
	const confirm = page.getByRole("alertdialog", { name: "Delete Le Monde?" });
	await expect(confirm).toHaveAccessibleDescription(/312 articles, 4 starred/);
	await expect(confirm).toHaveAccessibleDescription(
		/notes included: 3\. The saved searches of this source alone are deleted too: Rail\. Published feeds that stop: 1\./,
	);
	// The count, which arrives after the dialog opened, is read out too.
	await expect(confirm.getByText(/312 articles/)).toHaveAttribute(
		"aria-live",
		"polite",
	);
	await confirm.getByRole("button", { name: "Cancel" }).click();
	await expect(confirm).toBeHidden();
	await expect(dialog).toBeVisible();
	expect(requests).toEqual([]);

	await dialog.getByRole("button", { name: "Delete" }).click();
	await confirm.getByRole("button", { name: "Delete" }).click();
	await expect(page).toHaveURL("/sources");
	await expect(page.getByText("Deleted Le Monde.")).toBeVisible();
	expect(requests).toEqual(["DELETE"]);
});

test("a source of a site turned off says so and can't be fetched", async ({
	page,
	isMobile,
}) => {
	await serveSource(
		page,
		source({ kind: "x", text_choice: false, turned_off: true }),
	);
	await page.goto("/source/2");
	const notice = page.getByRole("region", { name: "Source problem" });
	await expect(notice).toContainText("Turned off in this version");
	if (!isMobile)
		await expect(
			page.getByRole("img", { name: "Turned off in this version" }),
		).toBeVisible();
	const dialog = await openDetails(page);
	await expect(dialog).toContainText("Turned off in this version");
	await expect(
		dialog.getByRole("button", { name: "Fetch now" }),
	).toBeDisabled();
});

test("a source its site signed out says so, with Sign in", async ({
	page,
	isMobile,
}) => {
	await serveSource(
		page,
		source({
			kind: "web",
			text_choice: false,
			turned_off: false,
			url: "https://www.reddit.com/r/selfhosted/",
			rules: {
				model: "gpt-5",
				written_at: "2026-11-02T10:00:00Z",
				changed_since: null,
				finds_fewer: false,
				via_browser: true,
				signed_out_since: "2026-11-20T10:00:00Z",
			},
		}),
	);
	await page.route("/api/browser/sign-in", (route) =>
		route.fulfill({ json: { sign_in: null } }),
	);
	await page.goto("/source/2");
	const notice = page.getByRole("region", { name: "Source problem" });
	await expect(notice).toContainText("Signed out since");
	if (!isMobile)
		await expect(
			page.getByRole("img", { name: "Signed out: sign in again" }),
		).toBeVisible();
	await expectAccessibleInBothSchemes(page, {
		screenshot: isMobile ? "signed-out-phone" : "signed-out-desktop",
	});
	await notice.getByRole("button", { name: "Sign in" }).click();
	await expect(page).toHaveURL(
		`/sign-in?${new URLSearchParams({ url: "https://www.reddit.com/r/selfhosted/" })}`,
	);
});

test("a source failing for 3 days says why, with Retry now", async ({
	page,
}) => {
	const { requests } = await serveSource(
		page,
		source({
			error_since: new Date(Date.now() - 4 * DAY).toISOString(),
			last_error: "Connection refused",
		}),
	);
	// In the details, in line with the rest.
	const details = await openDetails(page);
	const inDetails = details.getByRole("region", { name: "Source problem" });
	await expect(inDetails).toBeVisible();
	expect((await inDetails.boundingBox())?.x).toBe(
		(await details.getByText(/^RSS/).locator("..").boundingBox())?.x,
	);
	await page.goto("/source/2");
	const notice = page.getByRole("region", { name: "Source problem" });
	await expect(notice).toContainText("Can't be fetched for 4 days.");
	await expect(notice).toContainText("Connection refused");
	await page.evaluate(() => document.fonts.ready);
	await settled(page);
	const results = await new AxeBuilder({ page }).withTags(WCAG_TAGS).analyze();
	expect(results.violations).toEqual([]);
	await notice.getByRole("button", { name: "Retry now" }).click();
	await expect(
		page.getByText("Checking Le Monde for new articles."),
	).toBeVisible();
	expect(requests).toEqual(["fetch"]);
});

test("a mail folder whose password is refused says so the same day, with Edit URL", async ({
	page,
}) => {
	await serveSource(
		page,
		source({
			kind: "mail",
			url: "imaps://***@imap.example.com:993/News",
			text_choice: false,
			error_since: new Date(Date.now() - 2 * 60 * 60 * 1000).toISOString(),
			last_error: "The mail server refused the user name or password",
			login_refused: true,
		}),
	);
	await page.goto("/source/2");

	const notice = page.getByRole("region", { name: "Source problem" });
	await expect(notice).toContainText(
		"The mail server refused the user name or password.",
	);
	await notice.getByRole("button", { name: "Edit URL" }).click();
	await expect(page.getByRole("textbox", { name: "Address" })).toBeVisible();
});

test("a gone source offers a new address, checked by a preview", async ({
	page,
}) => {
	const { changes, previewed } = await serveSource(
		page,
		source({ status: "gone" }),
	);
	await page.goto("/source/2");
	const notice = page.getByRole("region", { name: "Source problem" });
	await expect(notice).toBeVisible();
	await page.evaluate(() => document.fonts.ready);
	await settled(page);
	const results = await new AxeBuilder({ page }).withTags(WCAG_TAGS).analyze();
	expect(results.violations).toEqual([]);
	await notice.getByRole("button", { name: "Edit URL" }).click();
	const dialog = page.getByRole("region", { name: "Source details" });
	const address = dialog.getByRole("textbox", { name: "Address" });
	// The shown URL hides credentials, so it must be typed again.
	await expect(address).toHaveValue("");
	await expect(address).toBeFocused();
	await address.fill("https://feedora.example.com/new.xml");
	await dialog.getByRole("button", { name: "Preview" }).click();
	await dialog.getByRole("button", { name: "Save" }).click();
	await expect(page.getByText("New address saved.")).toBeVisible();
	// Back on the details, and the source is no longer gone.
	await expect(dialog.getByRole("button", { name: "Edit URL" })).toBeFocused();
	await expect(notice).toHaveCount(0);
	expect(previewed).toEqual([
		{ url: "https://feedora.example.com/new.xml", source_id: 2 },
	]);
	expect(changes).toEqual([{ url: "https://feedora.example.com/new.xml" }]);
});

test("a gone source's Delete asks first", async ({ page }) => {
	await serveSource(page, source({ status: "gone" }));
	await page.goto("/source/2");
	await page
		.getByRole("region", { name: "Source problem" })
		.getByRole("button", { name: "Delete" })
		.click();
	await expect(
		page.getByRole("alertdialog", { name: "Delete Le Monde?" }),
	).toContainText("312 articles, 4 starred");
});

test("Saved pages can only be renamed or deleted", async ({ page }) => {
	await serveSource(
		page,
		source({
			kind: "pages",
			text_choice: false,
			turned_off: false,
			url: "feedora:pages",
			title: "Saved pages",
			feed_title: "Saved pages",
			custom_title: null,
		}),
	);
	const dialog = await openDetails(page);
	await expect(dialog.getByRole("textbox", { name: "Name" })).toBeVisible();
	await expect(dialog).toContainText("Leave empty to use Saved pages.");
	await expect(dialog.getByRole("button", { name: "Delete" })).toBeVisible();
	for (const name of ["Edit URL", "Fetch now", "Pause"]) {
		await expect(dialog.getByRole("button", { name })).toHaveCount(0);
	}
	await expect(dialog.getByText("Article text")).toHaveCount(0);
	await expect(dialog).not.toContainText("feedora:pages");
});

test("a web page says where its rules come from and reads its articles' pages", async ({
	page,
}) => {
	await serveSource(
		page,
		source({
			kind: "web",
			text_choice: false,
			turned_off: false,
			url: "https://news.example.com/latest",
			rules: {
				model: "gpt-5",
				written_at: "2026-11-02T10:00:00Z",
				changed_since: null,
				finds_fewer: false,
				via_browser: false,
				signed_out_since: null,
			},
		}),
	);
	const dialog = await openDetails(page);
	await expect(dialog).toContainText("Web page");
	await expect(dialog).toContainText("https://news.example.com/latest");
	await expect(
		dialog.getByText(
			"Read from the page with rules written by gpt-5 on Nov 2, 2026.",
			{ exact: true },
		),
	).toBeVisible();
	await expect(dialog.getByText("Article text", { exact: true })).toHaveCount(
		0,
	);
	for (const name of [
		"Edit URL",
		"Fetch now",
		"Analyze again",
		"Pause",
		"Delete",
	]) {
		await expect(dialog.getByRole("button", { name })).toBeVisible();
	}
});

test("a YouTube channel reads its videos' descriptions, with no Article text choice", async ({
	page,
}) => {
	await serveSource(
		page,
		source({
			kind: "youtube",
			text_choice: false,
			turned_off: false,
			url: "https://www.youtube.com/feeds/videos.xml?channel_id=UCaaaaaaaaaaaaaaaaaaaaaa",
		}),
	);
	const dialog = await openDetails(page);
	await expect(dialog).toContainText("YouTube");
	await expect(dialog.getByText("Article text", { exact: true })).toHaveCount(
		0,
	);
	for (const name of ["Edit URL", "Fetch now", "Pause", "Delete"]) {
		await expect(dialog.getByRole("button", { name })).toBeVisible();
	}
});

test("an X account reads its posts' own text, with no Article text choice", async ({
	page,
}) => {
	await serveSource(
		page,
		source({
			kind: "x",
			url: "https://x.com/i/user/11348282",
			text_choice: false,
			turned_off: false,
		}),
	);
	const dialog = await openDetails(page);
	await expect(dialog).toContainText("X ·");
	await expect(dialog.getByText("Article text", { exact: true })).toHaveCount(
		0,
	);
	for (const name of ["Edit URL", "Fetch now", "Pause", "Delete"]) {
		await expect(dialog.getByRole("button", { name })).toBeVisible();
	}
});

test("a Facebook Page reads its posts' own text, with no Article text choice", async ({
	page,
}) => {
	await serveSource(
		page,
		source({
			kind: "facebook",
			url: "https://www.facebook.com/54971236771",
			text_choice: false,
			turned_off: false,
		}),
	);
	const dialog = await openDetails(page);
	await expect(dialog).toContainText("Facebook ·");
	await expect(dialog.getByText("Article text", { exact: true })).toHaveCount(
		0,
	);
	for (const name of ["Edit URL", "Fetch now", "Pause", "Delete"]) {
		await expect(dialog.getByRole("button", { name })).toBeVisible();
	}
});

test("the address of a source that no longer exists says so", async ({
	page,
}) => {
	await serveSource(page, source());
	await page.goto("/sources/999");
	await expect(page.getByText("This no longer exists.")).toBeVisible();
});

test("in Arabic, a source's Latin name stays beside Back", async ({ page }) => {
	await serveSource(page, source());
	await page.route("/api/settings", (route) =>
		route.fulfill({
			json: { ...DEFAULT_SETTINGS, interface_language: "ar" },
		}),
	);
	await page.goto("/sources/2");
	const title = page.getByRole("heading", { name: "Le Monde", level: 2 });
	await expect(title).toBeVisible();
	const back = await page
		.getByRole("region", { name: "تفاصيل المصدر" })
		.getByRole("button")
		.first()
		.boundingBox();
	const name = await title.boundingBox();
	const gap = (back?.x ?? 0) - ((name?.x ?? 0) + (name?.width ?? 0));
	expect(Math.abs(gap)).toBeLessThan(24);
	// No wider than the name, which would start at its other end.
	expect(name?.width).toBeLessThan(120);
});
