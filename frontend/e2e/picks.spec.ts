import { expect, type Page, test } from "@playwright/test";
import type { Item, ItemRow, Source } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { isStatus, serveStatus, status } from "./status";

const SOURCE: Source = {
	id: 1,
	kind: "rss",
	url: "https://feedora.example.com/feed",
	title: "Le Monde",
	feed_title: "Le Monde",
	custom_title: null,
	text_from: "page",
	status: "active",
	unread: 2,
	error_since: null,
	last_error: null,
	last_new_at: null,
	fetched: true,
	icon_url: null,
	rules: null,
};

function item(id: number): Item {
	return {
		id,
		title: `Article ${id}`,
		url: `https://feedora.example.com/${id}`,
		author: null,
		published_at: "2026-11-03T09:30:00Z",
		first_seen_at: "2026-11-03T09:45:00Z",
		sources: [
			{ id: 1, title: "Le Monde", comments_url: null, comments_site: null },
		],
		text: `The text of article ${id}.`,
		content_from: "page",
		text_removed: false,
		page_blocked: null,
		has_feed_text: false,
		media: null,
		lang: "en",
		expected_seconds: 2,
		read: false,
		starred: false,
		picked: false,
		feedback: null,
		summary: null,
		has_discussion: false,
		discussion_summary: null,
		story: [],
		topics: [],
	};
}

function row({ id, title, url, read, starred, picked }: Item): ItemRow {
	return {
		id,
		title,
		url,
		sources: [{ id: 1, title: "Le Monde" }],
		published_at: null,
		first_seen_at: "2026-11-03T09:45:00Z",
		read,
		starred,
		picked,
		label: null,
		story_others: 0,
	};
}

/** Two articles whose state the server keeps: the Stream lists both,
    Picked the picked ones, and the status counts them. */
async function serve(page: Page) {
	const items: [Item, Item] = [item(1), item(2)];
	await serveStatus(page, {}, [SOURCE]);
	const picks = () => items.filter((i) => i.picked);
	await page.route(isStatus, (route) =>
		route.fulfill({
			json: status({
				unread: {
					stream: 2,
					sources: [{ id: 1, count: 2 }],
					saved: [],
					topics: [],
				},
				picked: picks().length,
			}),
		}),
	);
	await page.route(
		(url) => url.pathname === "/api/items",
		(route) => {
			const view = new URL(route.request().url()).searchParams.get("view");
			const shown = view === "picked" ? picks() : items;
			return route.fulfill({
				json: { items: shown.map(row), next_cursor: null, newest: "n" },
			});
		},
	);
	await page.route(/\/api\/items\/\d+(\/state)?$/, (route) => {
		const request = route.request();
		const id = Number(/\/items\/(\d+)/.exec(request.url())?.[1]);
		const found = items.find((i) => i.id === id);
		if (!found) return route.fulfill({ status: 404, json: {} });
		if (request.method() === "PUT") {
			Object.assign(found, request.postDataJSON());
			const { read, starred, picked, feedback } = found;
			return route.fulfill({
				json: { read, starred, picked, feedback, story_changed: [] },
			});
		}
		return route.fulfill({ json: found });
	});
	await page.route("/api/items/clear-picks", (route) => {
		const ids = picks().map((i) => i.id);
		for (const found of picks()) found.picked = false;
		return route.fulfill({ json: { ids } });
	});
	return items;
}

function sidebarPicked(page: Page) {
	return page.getByRole("navigation").getByRole("link", { name: /^Picked/ });
}

test("p and the reader's ⋯ pick an article, and Picked shows it until cleared", async ({
	page,
	isMobile,
}) => {
	await serve(page);
	await page.goto("/item/1");
	const reader = page.getByRole("region", { name: "Article", exact: true });
	await expect(
		reader.getByRole("heading", { name: "Article 1" }),
	).toBeVisible();
	if (isMobile) {
		await reader.getByRole("button", { name: "More actions" }).click();
		await page
			.getByRole("menuitem", { name: "Pick for the next digest" })
			.click();
	} else {
		await page.keyboard.press("p");
	}
	await expect(page.getByRole("alertdialog", { name: "Picked" })).toBeVisible();
	// Picked shows in the sidebar while it holds articles.
	if (isMobile) {
		await page.getByRole("button", { name: "Back to the list" }).click();
		await page.getByRole("button", { name: "Show sidebar" }).click();
	}
	await expect(sidebarPicked(page)).toContainText("1");
	await sidebarPicked(page).click();
	await expect(page).toHaveURL("/picked");
	const list = page.getByRole("region", { name: "Articles" });
	await expect(list.getByRole("link")).toHaveText([/Article 1/]);
	await expectAccessibleInBothSchemes(page, { screenshot: "picked" });

	// Clear picks empties it.
	await list.getByRole("button", { name: "List actions" }).click();
	await page.getByRole("menuitem", { name: "Clear picks" }).click();
	await expect(
		page.getByRole("alertdialog", { name: "Picks cleared" }),
	).toBeVisible();
	await expect(list.getByRole("link")).toHaveCount(0);
});

test("unpicking from the reader's ⋯ says so, and Undo picks it again", async ({
	page,
}) => {
	const [, second] = await serve(page);
	second.picked = true;
	await page.goto("/item/2");
	const reader = page.getByRole("region", { name: "Article", exact: true });
	await reader.getByRole("button", { name: "More actions" }).click();
	await page.getByRole("menuitem", { name: "Unpick" }).click();
	const toast = page.getByRole("alertdialog", { name: "Removed the pick" });
	await expect(toast).toBeVisible();
	await expect.poll(() => second.picked).toBe(false);
	await toast.getByRole("button", { name: "Undo" }).click();
	await expect.poll(() => second.picked).toBe(true);
});
