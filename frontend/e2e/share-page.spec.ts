import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import type { SavedPage, Source } from "../src/lib/apiTypes";
import { settled } from "./settled";
import { serveStatus } from "./status";

// The app targets WCAG 2.2 AA.
const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

const PAGE_URL = "https://news.example.com/2026/11/a-rather-long-story-address";

const SAVED_PAGES: Source = {
	id: 9,
	kind: "pages",
	url: "feedora:pages",
	title: "Saved pages",
	feed_title: "Saved pages",
	custom_title: null,
	text_from: "page",
	status: "active",
	unread: 1,
	error_since: null,
	last_error: null,
	last_new_at: null,
	icon_url: null,
};

/** Serves the app signed in and saves as the backend does, or refuses with
    `refusal`; records the pages saved. */
async function serve(page: Page, refusal?: { status: number; code: string }) {
	const saved: string[] = [];
	await serveStatus(page, {}, [SAVED_PAGES]);
	await page.route("/api/pages", (route) => {
		saved.push(route.request().postDataJSON().url);
		if (refusal) {
			return route.fulfill({
				status: refusal.status,
				contentType: "application/problem+json",
				json: { ...refusal, detail: "English detail" },
			});
		}
		const answer: SavedPage = {
			item_id: 42,
			known: false,
			source: SAVED_PAGES,
		};
		return route.fulfill({ json: answer });
	});
	return saved;
}

/** What Android sends: the link inside the text, after the title. */
const shared = `/save?${new URLSearchParams({
	title: "A story",
	text: `A story ${PAGE_URL}`,
})}`;

for (const colorScheme of ["light", "dark"] as const) {
	test(`a shared page is saved on Save only (${colorScheme})`, async ({
		page,
	}) => {
		await page.emulateMedia({ colorScheme });
		const saved = await serve(page);
		await page.goto(shared);
		await expect(
			page.getByRole("heading", { name: "Save page" }),
		).toBeVisible();
		await expect(page).toHaveTitle("Save page · Feedora");
		await expect(page.getByText(PAGE_URL)).toBeVisible();
		// Opening the page changed nothing.
		expect(saved).toEqual([]);
		// A long address wraps: the page never scrolls sideways, on a phone too.
		const overflows = await page.evaluate(
			() => document.documentElement.scrollWidth > innerWidth,
		);
		expect(overflows).toBe(false);
		await page.evaluate(() => document.fonts.ready);
		await settled(page);
		const results = await new AxeBuilder({ page })
			.withTags(WCAG_TAGS)
			.analyze();
		expect(results.violations).toEqual([]);

		await page.getByRole("button", { name: "Save", exact: true }).click();
		// The saved article replaces the page.
		await expect(page).toHaveURL("/source/9/item/42");
		expect(saved).toEqual([PAGE_URL]);
		await expect(page.getByText("Saved", { exact: true })).toBeVisible();
	});
}

test("Cancel saves nothing and goes to the stream", async ({ page }) => {
	const saved = await serve(page);
	await page.goto(`/save?url=${encodeURIComponent(PAGE_URL)}`);
	await page.getByRole("button", { name: "Cancel" }).click();
	await expect(page).toHaveURL("/");
	await expect(page.getByRole("heading", { name: "Stream" })).toBeVisible();
	expect(saved).toEqual([]);
});

test("a page that can't be saved shows why and can be retried", async ({
	page,
}) => {
	const saved = await serve(page, { status: 422, code: "not_a_page" });
	await page.goto(`/save?url=${encodeURIComponent(PAGE_URL)}`);
	await page.getByRole("button", { name: "Save", exact: true }).click();
	await expect(page.getByRole("alert")).toHaveText(
		"This address isn't a web page.",
	);
	await expect(page).toHaveURL(/^.*\/save\?/);
	await page.getByRole("button", { name: "Save", exact: true }).click();
	await expect.poll(() => saved).toEqual([PAGE_URL, PAGE_URL]);
});

test("a share without a web address offers nothing to save", async ({
	page,
}) => {
	await serve(page);
	await page.goto(`/save?${new URLSearchParams({ text: "Just some words" })}`);
	await expect(
		page.getByText("Nothing to save: what was shared has no web address."),
	).toBeVisible();
	await expect(
		page.getByRole("button", { name: "Save", exact: true }),
	).toHaveCount(0);
	await page.getByRole("button", { name: "Go to Stream" }).click();
	await expect(page).toHaveURL("/");
});

test("signed out, sign-in comes back to the shared page", async ({ page }) => {
	await page.route("/api/**", (route) =>
		route.fulfill({
			status: 401,
			contentType: "application/problem+json",
			json: { code: "not_signed_in", detail: "Sign in." },
		}),
	);
	await page.goto(shared);
	await expect(page).toHaveURL(/\/login\?next=/);

	const saved = await serve(page);
	await page.route("/api/auth/login", (route) =>
		route.fulfill({ status: 204 }),
	);
	await page.getByLabel("Username").fill("Reader");
	await page.getByLabel("Password").fill("Feedora1");
	await page.getByLabel("Password").press("Enter");
	await expect(page).toHaveURL(`/save?url=${encodeURIComponent(PAGE_URL)}`);
	await expect(page.getByText(PAGE_URL)).toBeVisible();
	expect(saved).toEqual([]);
});

test("Settings offers the bookmarklet with a mouse, the how on a touch screen", async ({
	page,
	baseURL,
	isMobile,
}) => {
	await serve(page);
	await page.goto("/settings#sources");
	const group = page.getByRole("region", { name: "Save to Feedora" });
	await expect(group).toContainText(
		"On Android, share it to the installed Feedora app. On iPhone, copy its link and paste it in Add source.",
	);
	const link = group.getByRole("link", { name: "Save to Feedora" });
	await settled(page);
	const results = await new AxeBuilder({ page }).withTags(WCAG_TAGS).analyze();
	expect(results.violations).toEqual([]);
	if (isMobile) {
		// Nothing can be dragged to a bookmarks bar there.
		await expect(link).toHaveCount(0);
		return;
	}
	await expect(link).toHaveAttribute(
		"href",
		`javascript:void(window.open(${JSON.stringify(`${baseURL}/save?url=`)}+encodeURIComponent(location.href)))`,
	);
	// Pressed here, it explains instead of running.
	await link.click();
	await expect(
		page.getByText(
			"Drag this button to your bookmarks bar, then use it on the page to save.",
		),
	).toBeVisible();
	await expect(page).toHaveURL("/settings#sources");
});
