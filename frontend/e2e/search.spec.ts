import { expect, type Page, test } from "@playwright/test";
import type { Item, SearchPage, SearchRow, Source } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { settled } from "./settled";
import { serveStatus } from "./status";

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
		fetched: true,
		icon_url: null,
		rules: null,
		text_choice: true,
		category_id: null,
		in_stream: true,
		turned_off: false,
	};
}

const SOURCES = [source(1, "Le Monde"), source(2, "LWN.net")];

function row(id: number, fields: Partial<SearchRow> = {}): SearchRow {
	return {
		id,
		title: `Article ${id}`,
		url: `https://feedora.example.com/${id}`,
		sources: [{ id: 1, title: "Le Monde" }],
		published_at: null,
		first_seen_at: new Date(Date.now() - id * 3_600_000).toISOString(),
		read: false,
		starred: false,
		picked: false,
		label: null,
		story_others: 0,
		picture: null,
		snippet: [],
		...fields,
	};
}

const ROWS = [
	row(1, {
		title: "Le noyau Linux 6.18 améliore la gestion de l'énergie",
		snippet: [
			{ text: "…", match: false },
			{ text: "la version 6.18 du noyau ", match: false },
			{ text: "Linux", match: true },
			{ text: " consomme moins sur les portables.", match: false },
		],
	}),
	row(2, { title: "Linux on the desktop, again", read: true, starred: true }),
];

/** Answers searches from `answer`, and records their queries. */
async function serveSearch(
	page: Page,
	answer: (query: URLSearchParams) => SearchRow[] = () => ROWS,
) {
	const requests: URLSearchParams[] = [];
	await serveStatus(page, {}, SOURCES);
	await page.route(
		(url) => url.pathname === "/api/search",
		(route) => {
			const query = new URL(route.request().url()).searchParams;
			requests.push(query);
			const json: SearchPage = { items: answer(query), next_cursor: null };
			return route.fulfill({ json });
		},
	);
	return requests;
}

function results(page: Page) {
	return page.getByRole("region", { name: "Articles" });
}

/** Serves the article of each row in `rows`, and accepts state changes. */
async function serveArticles(page: Page, rows: SearchRow[]) {
	await page.route(/\/api\/items\/\d+(\/state)?$/, (route) => {
		const request = route.request();
		if (request.method() === "PUT") {
			return route.fulfill({
				json: { read: true, starred: false, feedback: null },
			});
		}
		const id = Number(/\/items\/(\d+)/.exec(request.url())?.[1]);
		const found = rows.find((r) => r.id === id);
		const item: Item | undefined = found && {
			...found,
			picked: false,
			author: null,
			sources: [
				{ id: 1, title: "Le Monde", comments_url: null, comments_site: null },
			],
			text: "Le texte.",
			content_from: "page",
			text_removed: false,
			page_blocked: null,
			has_feed_text: false,
			own_text: false,
			media: null,
			lang: "fr",
			expected_seconds: 1,
			feedback: null,
			summary: null,
			has_discussion: false,
			discussion_summary: null,
			translations: [],
			story: [],
			topics: [],
		};
		return item
			? route.fulfill({ json: item })
			: route.fulfill({ status: 404 });
	});
}

test("results show their snippet with the matches marked", async ({ page }) => {
	const requests = await serveSearch(page);
	await page.goto("/search?q=linux");
	const links = results(page).getByRole("link");
	await expect(links).toHaveCount(2);
	await expect(links.first()).toContainText(
		"…la version 6.18 du noyau Linux consomme moins sur les portables.",
	);
	await expect(links.first().locator("mark")).toHaveText("Linux");
	// A title-only match has no snippet.
	await expect(links.nth(1).locator("mark")).toHaveCount(0);
	expect(requests.map(String)).toEqual(["q=linux"]);
	await expect(page).toHaveTitle("“linux” · Feedora");

	await expectAccessibleInBothSchemes(page);
});

test("the filters and Newest narrow and order the results", async ({
	page,
}) => {
	const requests = await serveSearch(page);
	const last = () => String(requests.at(-1));
	await page.goto("/search?q=linux");
	await expect(results(page).getByRole("link")).toHaveCount(2);

	// The list's Order menu, with search's two orders.
	await page.getByRole("button", { name: "Order: Most relevant" }).click();
	await expect(page.getByRole("menuitemradio")).toHaveText([
		"Most relevant",
		"Newest",
	]);
	await page.getByRole("menuitemradio", { name: "Newest" }).click();
	await expect.poll(last).toBe("q=linux&order=latest");
	await page.getByRole("button", { name: /All sources/ }).click();
	await page.getByRole("option", { name: "LWN.net" }).click();
	await expect.poll(last).toBe("q=linux&order=latest&source=2");
	await page.getByText("Starred only").click();
	await expect(
		page.getByRole("switch", { name: "Starred only" }),
	).toBeChecked();
	await expect.poll(last).toBe("q=linux&order=latest&source=2&starred=true");

	await page.getByRole("button", { name: /Any time/ }).click();
	await page.getByRole("option", { name: "Past week" }).click();
	await expect.poll(() => requests.at(-1)?.get("since")).toBeTruthy();
	const since = Date.parse(requests.at(-1)?.get("since") ?? "");
	expect(Math.abs(Date.now() - 7 * 86_400_000 - since)).toBeLessThan(60_000);
});

test("the results follow the words as they are typed", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, "The phone's drawer searches on Enter.");
	const requests = await serveSearch(page, (query) =>
		query.get("q") === "linux deskt" ? ROWS.slice(1) : ROWS,
	);
	await page.goto("/");
	await expect(page.getByRole("heading", { name: "Stream" })).toBeVisible();
	await page.keyboard.press("/");
	const box = page.getByRole("searchbox", { name: "Search articles" });
	await expect(box).toBeFocused();
	await box.pressSequentially("linux");
	await expect(page).toHaveURL("/search?q=linux");
	await expect(results(page).getByRole("link")).toHaveCount(2);
	await box.pressSequentially(" deskt");
	await expect(page).toHaveURL("/search?q=linux+deskt");
	await expect(results(page).getByRole("link")).toHaveCount(1);
	// The pause in typing sent only the words typed by then, never each key.
	expect(requests.map((query) => query.get("q"))).toEqual([
		"linux",
		"linux deskt",
	]);
	await expect(box).toBeFocused();

	// The new words took the search's place: Back leaves the search.
	await page.goBack();
	await expect(page).toHaveURL("/");
	await expect(box).toHaveValue("");

	// Another view opened before the pause in typing stays open.
	await page.clock.install();
	await box.pressSequentially("rust");
	await page.getByRole("link", { name: "Starred" }).click();
	await expect(page).toHaveURL("/starred");
	await page.clock.runFor(1000);
	await expect(page).toHaveURL("/starred");
});

test("the box's clear button empties the search and keeps typing there", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, "The phone's drawer searches on Enter.");
	await serveSearch(page);
	await page.goto("/search?q=linux");
	await expect(results(page).getByRole("link")).toHaveCount(2);
	const box = page.getByRole("searchbox", { name: "Search articles" });
	await expect(box).toHaveValue("linux");
	await page.getByRole("button", { name: "Clear search" }).click();
	await expect(box).toHaveValue("");
	await expect(box).toBeFocused();
	// As Escape does: the search view waits for new words.
	await expect(results(page)).toContainText("Type words to search");
	await box.pressSequentially("rust");
	await expect(page).toHaveURL("/search?q=rust");
});

test("the drawer's box searches on Enter", async ({ page, isMobile }) => {
	test.skip(!isMobile, "The desktop's sidebar is a pane.");
	await serveSearch(page);
	await page.goto("/");
	await page.getByRole("button", { name: "Show sidebar" }).click();
	const drawer = page.getByRole("dialog", { name: "Sources and views" });
	await drawer
		.getByRole("searchbox", { name: "Search articles" })
		.fill("linux");
	await expect(page).toHaveURL("/");
	await page.keyboard.press("Enter");
	await expect(page).toHaveURL("/search?q=linux");
	await expect(drawer).toBeHidden();
	await expect(results(page).getByRole("link")).toHaveCount(2);
	await settled(page);
});

test("words that can't be searched get a hint, and none found say so", async ({
	page,
}) => {
	const requests = await serveSearch(page, () => []);
	await page.goto("/search?q=--");
	await expect(results(page)).toContainText("Type words to search");
	await page.goto("/search?q=zzz");
	await expect(results(page)).toContainText("No articles match.");
	expect(requests.map(String)).toEqual(["q=zzz"]);
});

test("an opened result keeps the search", async ({ page, isMobile }) => {
	await serveSearch(page);
	await page.route("/api/items/1", (route) => route.fulfill({ status: 404 }));
	await page.goto("/search?q=linux");
	await results(page).getByRole("link").first().click();
	await expect(page).toHaveURL("/search/item/1?q=linux");
	if (!isMobile) {
		await expect(results(page).getByRole("link").first()).toHaveAttribute(
			"aria-current",
			"page",
		);
	}
});

test("Previous and Next step through the results", async ({ page }) => {
	await serveSearch(page);
	await serveArticles(page, ROWS);
	await page.goto("/search?q=linux");
	await results(page).getByRole("link").first().click();
	const heading = page
		.getByRole("region", { name: "Article", exact: true })
		.getByRole("heading", { level: 2 });
	await expect(heading).toHaveText(ROWS[0]?.title ?? "");
	const bar = page.getByRole("toolbar", { name: "Article actions" });
	const next = bar.getByRole("button", { name: "Next article" });
	await next.click();
	await expect(heading).toHaveText(ROWS[1]?.title ?? "");
	await expect(next).toBeDisabled();
	await bar.getByRole("button", { name: "Previous article" }).click();
	await expect(heading).toHaveText(ROWS[0]?.title ?? "");
	// Back leaves the article for the results, not the previous article.
	await page.goBack();
	await expect(page).toHaveURL(/\/search\?q=linux$/);
});

test("Pick these N picks the results, with Undo and a way to Picked", async ({
	page,
}) => {
	await serveSearch(page);
	const picks = [{ id: 9, picked_at: "2026-12-01T10:00:00Z" }];
	const calls: string[] = [];
	await page.route("/api/picks", (route) => {
		const request = route.request();
		calls.push(`${request.method()} ${request.postData() ?? ""}`);
		return request.method() === "GET"
			? route.fulfill({ json: { picks } })
			: route.fulfill({ json: { ids: [9] } });
	});
	await page.route(
		(url) => url.pathname === "/api/items/pick-search",
		(route) => {
			calls.push(`POST ${new URL(route.request().url()).search}`);
			return route.fulfill({ json: { ids: [1, 2] } });
		},
	);
	await page.goto("/search?q=linux");
	await expect(results(page).getByRole("link")).toHaveCount(2);
	await page.getByRole("button", { name: "List actions" }).click();
	await page.getByRole("menuitem", { name: "Pick these 2" }).click();
	await expect(page.getByText("Picked 2 articles")).toBeVisible();
	await page.getByRole("button", { name: "Undo" }).click();
	await expect.poll(() => calls.length).toBe(3);
	expect(calls).toEqual([
		"GET ",
		"POST ?q=linux",
		`PUT ${JSON.stringify({ picks })}`,
	]);
});
