import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import type { SavedSearch, SearchPage, Source } from "../src/lib/apiTypes";
import { settled } from "./settled";
import { serveStatus } from "./status";

// The app targets WCAG 2.2 AA.
const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

function source(id: number, title: string): Source {
	return {
		id,
		kind: "rss",
		url: `https://feedora.example.com/feed/${id}`,
		title,
		feed_title: title,
		custom_title: null,
		text_from: "page",
		status: "active",
		unread: 0,
		error_since: null,
		last_error: null,
		last_new_at: null,
		icon_url: null,
	};
}

const SOURCES = [source(1, "Le Monde"), source(2, "LWN.net")];

const KERNEL: SavedSearch = {
	id: 5,
	name: "Kernel",
	query: "linux",
	source_id: 2,
};

/** Serves the saved searches, the first of them counted 3 unread, and records
    the list's queries. */
async function serveSaved(page: Page, saved: SavedSearch[]) {
	await serveStatus(
		page,
		{
			unread: {
				stream: 3,
				sources: [{ id: 2, count: 3 }],
				saved: saved.slice(0, 1).map(({ id }) => ({ id, count: 3 })),
			},
		},
		SOURCES,
	);
	await page.route("/api/saved-searches", (route) =>
		route.request().method() === "GET"
			? route.fulfill({ json: saved })
			: route.fallback(),
	);
	const lists: string[] = [];
	page.on("request", (request) => {
		const url = new URL(request.url());
		if (url.pathname === "/api/items") lists.push(url.search);
	});
	return lists;
}

async function showSidebar(page: Page, isMobile: boolean) {
	if (isMobile)
		await page.getByRole("button", { name: "Show sidebar" }).click();
	return page.getByRole("navigation", { name: "Sources and views" });
}

for (const colorScheme of ["light", "dark"] as const) {
	test(`a saved search is a list view in the sidebar (${colorScheme})`, async ({
		page,
		isMobile,
	}) => {
		await page.emulateMedia({ colorScheme });
		const lists = await serveSaved(page, [KERNEL]);
		await page.goto("/saved/5");
		await expect(page.getByRole("heading", { name: "Kernel" })).toBeVisible();
		await expect(page).toHaveTitle("(3) Kernel · Feedora");
		// The controls of any list.
		await expect(page.getByRole("radio", { name: "Unread" })).toBeChecked();
		await expect(
			page.getByRole("button", { name: /Mark all as read/ }),
		).toBeVisible();
		await expect.poll(() => lists).toContain("?view=saved&id=5&unread=true");

		const sidebar = await showSidebar(page, isMobile);
		await expect(
			sidebar.getByRole("heading", { name: "Saved searches" }),
		).toBeVisible();
		const link = sidebar.getByRole("link", { name: /Kernel/ });
		await expect(link).toContainText("3");
		await expect(link).toHaveAttribute("aria-current", "page");

		await settled(page);
		await page.screenshot({
			path: test.info().outputPath(`saved-${colorScheme}.png`),
		});
		const axe = await new AxeBuilder({ page }).withTags(WCAG_TAGS).analyze();
		expect(axe.violations).toEqual([]);
	});
}

test("no saved searches, no group", async ({ page, isMobile }) => {
	await serveSaved(page, []);
	await page.goto("/");
	const sidebar = await showSidebar(page, isMobile);
	await expect(sidebar.getByRole("heading", { name: "Sources" })).toBeVisible();
	await expect(
		sidebar.getByRole("heading", { name: "Saved searches" }),
	).toHaveCount(0);
});

for (const colorScheme of ["light", "dark"] as const) {
	test(`Save search names the words and source, then opens the view (${colorScheme})`, async ({
		page,
	}) => {
		await page.emulateMedia({ colorScheme });
		const saved: SavedSearch[] = [];
		await serveSaved(page, saved);
		await page.route(
			(url) => url.pathname === "/api/search",
			(route) => {
				const json: SearchPage = { items: [], next_cursor: null };
				return route.fulfill({ json });
			},
		);
		const posts: unknown[] = [];
		await page.route("/api/saved-searches", (route) => {
			if (route.request().method() !== "POST") return route.fallback();
			posts.push(route.request().postDataJSON());
			saved.push(KERNEL);
			return route.fulfill({ status: 201, json: KERNEL });
		});
		await page.goto("/search?q=linux");
		await page.getByRole("button", { name: /All sources/ }).click();
		await page.getByRole("option", { name: "LWN.net" }).click();

		await page.getByRole("button", { name: "Save search" }).click();
		const dialog = page.getByRole("dialog", { name: "Save search" });
		const name = dialog.getByRole("textbox", { name: "Name" });
		await expect(name).toHaveValue("linux");
		await expect(dialog).toContainText("the articles of LWN.net");
		await settled(page);
		await page.screenshot({
			path: test.info().outputPath(`save-${colorScheme}.png`),
		});
		const axe = await new AxeBuilder({ page }).withTags(WCAG_TAGS).analyze();
		expect(axe.violations).toEqual([]);

		await name.fill("Kernel");
		await name.press("Enter");
		await expect(page).toHaveURL("/saved/5");
		expect(posts).toEqual([{ name: "Kernel", query: "linux", source_id: 2 }]);
		await expect(page.getByRole("heading", { name: "Kernel" })).toBeVisible();
	});
}

test("Save search waits for words to search", async ({ page }) => {
	await serveSaved(page, []);
	await page.goto("/search?q=%21%21%21");
	await expect(
		page.getByRole("button", { name: "Save search" }),
	).toBeDisabled();
});
