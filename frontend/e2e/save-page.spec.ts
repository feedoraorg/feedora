// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import type {
	Item,
	ItemRow,
	Preview,
	SavedPage,
	Source,
} from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { listAction } from "./listActions";
import { serveStatus } from "./status";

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
		fetched: true,
		icon_url: null,
		rules: null,
		text_choice: kind === "rss" || kind === "hn",
		category_id: null,
		in_stream: true,
		auto_summaries: false,
		turned_off: false,
		login_refused: false,
	};
}

const SAVED_PAGES = source(9, "pages", "Saved pages");
const BLOG = source(1, "rss", "A blog");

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

test("a page without a feed is saved as an article", async ({
	page,
	isMobile,
}) => {
	const saved = await serve(
		page,
		[source(1, "rss", "A blog"), SAVED_PAGES],
		() => null,
	);
	const dialog = await openAddSource(page, isMobile);
	await expect(dialog).toContainText("This page has no feed.");
	const field = dialog.getByRole("textbox", { name: "Address" });
	await expect(field).not.toHaveAttribute("aria-invalid", "true");
	await expect(
		dialog.getByRole("button", { name: "Add", exact: true }),
	).toHaveCount(0);
	await expectAccessibleInBothSchemes(page);

	await dialog.getByRole("button", { name: "Save as article" }).click();
	await expect(dialog).toBeHidden();
	expect(saved).toEqual([PAGE_URL]);
	await expect(page.getByText("Saved", { exact: true })).toBeVisible();
	if (isMobile) {
		// The drawer closed with the dialog.
		await expect(page.getByRole("button", { name: "Add source" })).toBeHidden();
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
	await listAction(page, "Source details");
	const details = page.getByRole("region", { name: "Source details" });
	await details.getByRole("button", { name: "Edit URL" }).click();
	await details.getByRole("textbox", { name: "Address" }).fill(PAGE_URL);
	await details.getByRole("button", { name: "Preview" }).click();
	await expect(
		details.getByText("No feed found at this address."),
	).toBeVisible();
	await expect(
		details.getByRole("button", { name: /Save as article|Save this page/ }),
	).toHaveCount(0);
});

test("the sidebar lists Saved pages first, only once it holds an article", async ({
	page,
	isMobile,
}) => {
	// As the server lists them: Saved pages first, whatever its name.
	const sources = [
		{
			...SAVED_PAGES,
			title: "Zz later",
			custom_title: "Zz later",
			last_new_at: null,
			fetched: true,
		},
		source(1, "rss", "A blog"),
	];
	await serveStatus(page, {}, sources);
	await page.goto("/");
	if (isMobile) {
		await page.getByRole("button", { name: "Show sidebar" }).click();
	}
	const list = page.getByRole("group", { name: "Sources", exact: true });
	await expect(list.getByRole("link")).toHaveText(["A blog"]);

	sources[0] = { ...sources[0], last_new_at: "2026-11-09T08:00:00Z" } as Source;
	await page.reload();
	if (isMobile) {
		await page.getByRole("button", { name: "Show sidebar" }).click();
	}
	await expect(list.getByRole("link")).toHaveText([/^Zz later/, /^A blog/]);
});

function article(id: number, sources: Source[]): Item {
	return {
		id,
		title: `Article ${id}`,
		url: `https://news.example.com/${id}`,
		author: null,
		published_at: null,
		first_seen_at: "2026-11-09T08:00:00Z",
		listed_at: "2026-11-09T08:00:00Z",
		sources: sources.map(({ id, title }) => ({
			id,
			title,
			comments_url: null,
			comments_site: null,
		})),
		text: "Some text.",
		content_from: "page",
		text_removed: false,
		page_blocked: null,
		has_feed_text: false,
		own_text: false,
		media: null,
		lang: "en",
		expected_seconds: 10,
		read: false,
		starred: true,
		picked: false,
		feedback: null,
		summary: null,
		has_discussion: false,
		discussion_summary: null,
		translations: [],
		story: [],
		topics: [],
		highlights: [],
	};
}

/** Serves `items` in the list and the reader; records the saved pages
    deleted. */
async function serveArticles(page: Page, items: Item[]) {
	const rows: ItemRow[] = items.map(({ id, title, url, read, starred }) => ({
		id,
		title,
		url,
		sources: [{ id: 9, title: "Saved pages" }],
		published_at: null,
		first_seen_at: "2026-11-09T08:00:00Z",
		listed_at: "2026-11-09T08:00:00Z",
		read,
		starred,
		picked: false,
		label: null,
		story_others: 0,
		picture: null,
	}));
	await serveStatus(
		page,
		{},
		[{ ...SAVED_PAGES, last_new_at: "2026-11-09T08:00:00Z" }, BLOG],
		{ items: rows, next_cursor: null, newest: "newest-1" },
	);
	await page.route(/\/api\/items\/\d+$/, (route) => {
		const id = Number(/\/items\/(\d+)/.exec(route.request().url())?.[1]);
		return route.fulfill({ json: items.find((item) => item.id === id) });
	});
	// Opening an article marks it read.
	await page.route(/\/api\/items\/\d+\/state$/, (route) =>
		route.fulfill({ json: { read: true, starred: true, feedback: null } }),
	);
	const deleted: string[] = [];
	await page.route(/\/api\/pages\/\d+$/, (route) => {
		deleted.push(
			`${route.request().method()} ${new URL(route.request().url()).pathname}`,
		);
		return route.fulfill({ status: 204 });
	});
	return deleted;
}

test("a saved page is deleted from the reader after a confirmation", async ({
	page,
}) => {
	const deleted = await serveArticles(page, [article(42, [SAVED_PAGES])]);
	await page.goto("/source/9/item/42");
	await page.getByRole("button", { name: "More actions" }).click();
	await page.getByRole("menuitem", { name: "Delete saved page" }).click();
	const dialog = page.getByRole("alertdialog", {
		name: "Delete this saved page?",
	});
	await expect(dialog).toHaveAccessibleDescription(
		"The article is deleted with its text, highlights and notes, even when starred.",
	);
	await expectAccessibleInBothSchemes(page);

	await dialog.getByRole("button", { name: "Cancel" }).click();
	await expect(dialog).toBeHidden();
	expect(deleted).toEqual([]);

	await page.getByRole("button", { name: "More actions" }).click();
	await page.getByRole("menuitem", { name: "Delete saved page" }).click();
	await dialog.getByRole("button", { name: "Delete" }).click();
	await expect(page).toHaveURL("/source/9");
	await expect(page.getByText("Saved page deleted")).toBeVisible();
	expect(deleted).toEqual(["DELETE /api/pages/42"]);
});

test("a saved page also in a feed says it stays there", async ({ page }) => {
	await serveArticles(page, [article(43, [BLOG, SAVED_PAGES])]);
	await page.goto("/item/43");
	await page.getByRole("button", { name: "More actions" }).click();
	await page.getByRole("menuitem", { name: "Delete saved page" }).click();
	await expect(
		page.getByRole("alertdialog", { name: "Delete this saved page?" }),
	).toContainText("It stays in A blog: only Saved pages loses it.");
	await page.getByRole("button", { name: "Delete", exact: true }).click();
	await expect(page.getByText("Saved page deleted")).toBeVisible();
	await expect(page).toHaveURL("/");
});

test("a feed article can't be deleted alone", async ({ page }) => {
	await serveArticles(page, [article(44, [BLOG])]);
	await page.goto("/item/44");
	await page.getByRole("button", { name: "More actions" }).click();
	await expect(
		page.getByRole("menuitem", { name: "Copy as Markdown" }),
	).toBeVisible();
	await expect(
		page.getByRole("menuitem", { name: "Delete saved page" }),
	).toHaveCount(0);
});
