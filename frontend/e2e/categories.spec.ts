// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import type { Category, Source } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { listAction } from "./listActions";
import { serveStatus } from "./status";

function source(id: number, title: string, category_id: number | null): Source {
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
		fetched: true,
		icon_url: null,
		rules: null,
		category_id,
		in_stream: true,
		auto_summaries: false,
		text_choice: true,
		turned_off: false,
		login_refused: false,
	};
}

const NEWS: Category = { id: 4, name: "News sites" };
const SOURCES = [
	source(1, "Le Monde", 4),
	source(2, "LWN.net", null),
	source(3, "The Verge", 4),
];

/** Serves the News sites category, counted 5 unread, its two sources and one
    without a category; records the list's queries. */
async function serveCategories(page: Page, categories: Category[] = [NEWS]) {
	await serveStatus(
		page,
		{
			unread: {
				stream: 7,
				today: 0,
				sources: [
					{ id: 1, count: 2 },
					{ id: 2, count: 2 },
					{ id: 3, count: 3 },
				],
				saved: [],
				topics: [],
				categories: categories.map(({ id }) => ({ id, count: 5 })),
				trends: [],
			},
		},
		SOURCES,
	);
	await page.route("/api/categories", (route) =>
		route.fulfill({ json: categories }),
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

test("a category is a list view, its sources under it in the sidebar", async ({
	page,
	isMobile,
}) => {
	const lists = await serveCategories(page);
	await page.goto("/category/4");
	await expect(
		page.getByRole("heading", { name: "News sites", level: 1 }),
	).toBeVisible();
	await expect(page).toHaveTitle("(5) News sites · Feedora");
	await expect.poll(() => lists).toContain("?view=category&id=4&unread=true");

	const sidebar = await showSidebar(page, isMobile);
	const link = sidebar.getByRole("link", { name: /News sites/ });
	await expect(link).toContainText("5");
	await expect(link).toHaveAttribute("aria-current", "page");
	// Its sources show once the chevron is pressed; the others stay.
	await expect(sidebar.getByRole("link", { name: /Le Monde/ })).toHaveCount(0);
	await expect(sidebar.getByRole("link", { name: /LWN\.net/ })).toBeVisible();
	const chevron = sidebar.getByRole("button", {
		name: "Sources of News sites",
	});
	await expect(chevron).toHaveAttribute("aria-expanded", "false");
	await chevron.click();
	// They are a group that the chevron names and controls.
	const sources = sidebar.getByRole("group", {
		name: "Sources of News sites",
	});
	await expect(sources.getByRole("link", { name: /Le Monde/ })).toBeVisible();
	await expect(sources.getByRole("link", { name: /The Verge/ })).toBeVisible();
	await expect(sources.getByRole("link", { name: /LWN\.net/ })).toHaveCount(0);
	await expect(chevron).toHaveAttribute(
		"aria-controls",
		(await sources.getAttribute("id")) ?? "",
	);
	await expect(
		sidebar.getByRole("button", { name: "Sources of News sites" }),
	).toHaveAttribute("aria-expanded", "true");

	await expectAccessibleInBothSchemes(page, { screenshot: "categories" });

	// Remembered on the device.
	await page.reload();
	const again = await showSidebar(page, isMobile);
	await expect(again.getByRole("link", { name: /Le Monde/ })).toBeVisible();
});

test("a source's view shows its category's sources", async ({
	page,
	isMobile,
}) => {
	await serveCategories(page);
	await page.goto("/source/3");
	const sidebar = await showSidebar(page, isMobile);
	await expect(
		sidebar.getByRole("link", { name: /The Verge/ }),
	).toHaveAttribute("aria-current", "page");
});

test("without categories, Sources is as before", async ({ page, isMobile }) => {
	await serveCategories(page, []);
	await page.goto("/");
	const sidebar = await showSidebar(page, isMobile);
	await expect(sidebar.getByRole("link", { name: /Le Monde/ })).toBeVisible();
	await expect(sidebar.getByRole("button", { name: /sources of/ })).toHaveCount(
		0,
	);
});

test("Source details puts the source in a category", async ({ page }) => {
	await serveCategories(page);
	const sent: unknown[] = [];
	await page.route("/api/sources/2", (route) => {
		const body = route.request().postDataJSON();
		sent.push(body);
		return route.fulfill({ json: { ...SOURCES[1], category_id: 4 } });
	});
	await page.goto("/source/2");
	await listAction(page, "Source details");
	const field = page.getByRole("combobox", { name: "Category" });
	await expect(field).toHaveValue("");
	await field.fill("news");
	await page.getByRole("option", { name: "News sites" }).click();
	await expect.poll(() => sent).toEqual([{ category: "News sites" }]);
});

test("a new category typed is kept when Source details closes", async ({
	page,
}) => {
	await serveCategories(page);
	const sent: unknown[] = [];
	await page.route("/api/sources/2", (route) => {
		sent.push(route.request().postDataJSON());
		return route.fulfill({ json: { ...SOURCES[1], category_id: 5 } });
	});
	await page.goto("/source/2");
	await listAction(page, "Source details");
	const dialog = page.getByRole("region", { name: "Source details" });
	await page.getByRole("combobox", { name: "Category" }).fill("Tech");
	// Escape closes the suggestions, then Close the details.
	await page.keyboard.press("Escape");
	await dialog
		.getByRole("button", { name: "All sources" })
		.locator("visible=true")
		.click();
	await expect(page).toHaveURL("/sources");
	await expect.poll(() => sent).toEqual([{ category: "Tech" }]);
});

test("Edit category renames it, and refuses another's name", async ({
	page,
}) => {
	await serveCategories(page);
	const names: string[] = [];
	await page.route("/api/categories/4", (route) => {
		const { name } = route.request().postDataJSON();
		names.push(name);
		return name === "Blogs"
			? route.fulfill({
					status: 409,
					contentType: "application/problem+json",
					json: { code: "category_exists", detail: "Taken." },
				})
			: route.fulfill({ json: { id: 4, name } });
	});
	await page.goto("/category/4");
	await listAction(page, "Edit category");
	const dialog = page.getByRole("dialog", { name: "Edit category" });
	const name = dialog.getByRole("textbox", { name: "Name" });
	await name.fill("Blogs");
	await dialog.getByRole("button", { name: "Save" }).click();
	await expect(
		dialog.getByText("Another category has this name."),
	).toBeVisible();
	await expect(name).toBeFocused();
	await name.fill("Press");
	await dialog.getByRole("button", { name: "Save" }).click();
	await expect(dialog).toHaveCount(0);
	expect(names).toEqual(["Blogs", "Press"]);
});

test("deleting a category asks first, then opens the Stream", async ({
	page,
}) => {
	await serveCategories(page);
	let deleted = false;
	await page.route("/api/categories/4", (route) => {
		deleted = route.request().method() === "DELETE";
		return route.fulfill({ status: 204 });
	});
	await page.goto("/category/4");
	await listAction(page, "Edit category");
	await page.getByRole("button", { name: "Delete", exact: true }).click();
	const confirm = page.getByRole("alertdialog", {
		name: "Delete “News sites”?",
	});
	await confirm.getByRole("button", { name: "Delete category" }).click();
	await expect(page).toHaveURL("/");
	expect(deleted).toBe(true);
});

test("a category has a feed address and can be a digest's From", async ({
	page,
}) => {
	await serveCategories(page);
	await page.goto("/category/4");
	await listAction(page, "Feed address…");
	await expect(
		page.getByRole("switch", { name: "Publish as a feed" }),
	).toBeVisible();
	await page.keyboard.press("Escape");

	await page.goto("/digests");
	await page.getByRole("button", { name: "New digest" }).click();
	const form = page.getByRole("dialog", { name: "New digest" });
	await form.getByRole("button", { name: /From/ }).click();
	await expect(
		page.getByRole("listbox").getByRole("group", { name: "Categories" }),
	).toContainText("News sites");
});
