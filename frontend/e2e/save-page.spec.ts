import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import type { Preview, SavedPage, Source } from "../src/lib/apiTypes";
import { settled } from "./settled";
import { serveStatus } from "./status";

// The app targets WCAG 2.2 AA.
const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

const PAGE_URL = "https://news.example.com/a-story";
const FEED = "https://news.example.com/feed.xml";

function source(id: number, kind: Source["kind"], title: string): Source {
	return {
		id,
		kind,
		url: kind === "pages" ? "feedora:pages" : FEED,
		title,
		feed_title: title,
		custom_title: null,
		text_from: "page",
		status: "active",
		unread: 1,
		error_since: null,
		last_error: null,
		last_new_at: null,
		icon_url: null,
	};
}

const SAVED_PAGES = source(9, "pages", "Saved pages");

/** Serves `sources`, previews from `preview`, and saves as the backend does;
    records the pages saved. */
async function serve(
	page: Page,
	sources: Source[],
	preview: () => Preview | null,
	known = false,
) {
	const saved: string[] = [];
	await serveStatus(page, {}, sources);
	await page.route("/api/sources/preview", (route) => {
		const answer = preview();
		return answer
			? route.fulfill({ json: answer })
			: route.fulfill({
					status: 422,
					contentType: "application/problem+json",
					json: { status: 422, code: "no_feed_found", detail: "No feed" },
				});
	});
	await page.route("/api/pages", (route) => {
		saved.push(route.request().postDataJSON().url);
		const answer: SavedPage = { item_id: 42, known, source: SAVED_PAGES };
		return route.fulfill({ json: answer });
	});
	return saved;
}

async function openAddSource(page: Page, isMobile: boolean) {
	await page.goto("/");
	await expect(page.getByRole("heading", { name: "Stream" })).toBeVisible();
	if (isMobile) {
		await page.getByRole("button", { name: "Show sidebar" }).click();
	}
	await page.getByRole("button", { name: "Add source" }).click();
	const dialog = page.getByRole("dialog", { name: "Add a source" });
	await dialog.getByRole("textbox", { name: "Address" }).fill(PAGE_URL);
	await dialog.getByRole("button", { name: "Preview" }).click();
	return dialog;
}

for (const colorScheme of ["light", "dark"] as const) {
	test(`a page without a feed is saved as an article (${colorScheme})`, async ({
		page,
		isMobile,
	}) => {
		await page.emulateMedia({ colorScheme });
		const saved = await serve(
			page,
			[source(1, "rss", "A blog"), SAVED_PAGES],
			() => null,
		);
		const dialog = await openAddSource(page, isMobile);
		await expect(dialog).toContainText(
			"This page has no feed. You can save it as an article.",
		);
		const field = dialog.getByRole("textbox", { name: "Address" });
		await expect(field).not.toHaveAttribute("aria-invalid", "true");
		await expect(
			dialog.getByRole("button", { name: "Add", exact: true }),
		).toHaveCount(0);
		await page.evaluate(() => document.fonts.ready);
		await settled(page);
		const results = await new AxeBuilder({ page })
			.withTags(WCAG_TAGS)
			.analyze();
		expect(results.violations).toEqual([]);

		await dialog.getByRole("button", { name: "Save as article" }).click();
		await expect(dialog).toBeHidden();
		expect(saved).toEqual([PAGE_URL]);
		await expect(page.getByText("Saved", { exact: true })).toBeVisible();
		if (isMobile) {
			// The drawer closed with the dialog.
			await expect(
				page.getByRole("button", { name: "Add source" }),
			).toBeHidden();
		}
		await page.getByRole("button", { name: "Open", exact: true }).click();
		await expect(page).toHaveURL("/source/9/item/42");
		if (!isMobile) {
			// The phone shows the reader alone.
			await expect(
				page.getByRole("heading", { name: "Saved pages" }),
			).toBeVisible();
		}
		// Open closed the toast.
		await expect(page.getByText("Saved", { exact: true })).toHaveCount(0);
	});
}

test("a page that links to a feed can be saved instead", async ({
	page,
	isMobile,
}) => {
	const preview: Preview = {
		source: {
			kind: "rss",
			url: FEED,
			title: "News",
			icon_url: null,
			default_icon: "rss",
			headlines: [],
		},
		feeds: [],
	};
	const saved = await serve(page, [SAVED_PAGES], () => preview, true);
	const dialog = await openAddSource(page, isMobile);
	await expect(dialog.getByRole("region", { name: "Preview" })).toContainText(
		"News",
	);
	await dialog.getByRole("button", { name: "Save this page instead" }).click();
	await expect(dialog).toBeHidden();
	expect(saved).toEqual([PAGE_URL]);
	await expect(page.getByText("Already in Feedora")).toBeVisible();
});

test("a feed's own address offers no save", async ({ page, isMobile }) => {
	const preview: Preview = {
		source: {
			kind: "rss",
			url: PAGE_URL,
			title: "News",
			icon_url: null,
			default_icon: "rss",
			headlines: [],
		},
		feeds: [],
	};
	await serve(page, [SAVED_PAGES], () => preview);
	const dialog = await openAddSource(page, isMobile);
	await expect(dialog.getByRole("region", { name: "Preview" })).toBeVisible();
	await expect(
		dialog.getByRole("button", { name: "Save this page instead" }),
	).toHaveCount(0);
	await expect(
		dialog.getByRole("button", { name: "Add", exact: true }),
	).toBeEnabled();
});

test("a page with several feeds can be saved too", async ({
	page,
	isMobile,
}) => {
	const saved = await serve(page, [SAVED_PAGES], () => ({
		source: null,
		feeds: [
			{ url: FEED, title: "Articles" },
			{ url: `${FEED}?comments`, title: "Comments" },
		],
	}));
	const dialog = await openAddSource(page, isMobile);
	await expect(dialog.getByRole("radio")).toHaveCount(2);
	await dialog.getByRole("button", { name: "Save this page instead" }).click();
	await expect(dialog).toBeHidden();
	expect(saved).toEqual([PAGE_URL]);
});

test("a new address for a source offers no save", async ({ page }) => {
	const feed = source(1, "rss", "A blog");
	await serve(page, [feed], () => null);
	await page.goto("/source/1");
	await page.getByRole("button", { name: "Source details" }).click();
	const dialog = page.getByRole("dialog", { name: "Source details" });
	await dialog.getByRole("button", { name: "Edit URL" }).click();
	await dialog.getByRole("textbox", { name: "Address" }).fill(PAGE_URL);
	await dialog.getByRole("button", { name: "Preview" }).click();
	await expect(
		dialog.getByText("No feed found at this address."),
	).toBeVisible();
	await expect(
		dialog.getByRole("button", { name: /Save as article|Save this page/ }),
	).toHaveCount(0);
});

test("the sidebar lists Saved pages first, only once it holds an article", async ({
	page,
	isMobile,
}) => {
	// As the server lists them: Saved pages first, whatever its name.
	const sources = [
		{ ...SAVED_PAGES, title: "Zz later", last_new_at: null },
		source(1, "rss", "A blog"),
	];
	await serveStatus(page, {}, sources);
	await page.goto("/");
	if (isMobile) {
		await page.getByRole("button", { name: "Show sidebar" }).click();
	}
	const list = page
		.getByRole("heading", { name: "Sources" })
		.locator("xpath=../following-sibling::ul[1]");
	await expect(list.getByRole("link")).toHaveText(["A blog"]);

	sources[0] = { ...sources[0], last_new_at: "2026-11-09T08:00:00Z" } as Source;
	await page.reload();
	if (isMobile) {
		await page.getByRole("button", { name: "Show sidebar" }).click();
	}
	await expect(list.getByRole("link")).toHaveText([/^Zz later/, /^A blog/]);
});
