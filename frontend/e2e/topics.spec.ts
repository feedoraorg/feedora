import { expect, type Page, test } from "@playwright/test";
import type { Item, SavedSearch, Status, Topic } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { isStatus, serveStatus, status } from "./status";

function topic(id: number, name: string): Topic {
	return { id, name, description: "", keywords: "" };
}

const KERNEL = topic(
	4,
	"Kernel scheduling, memory management and file systems",
);
// Alphabetical, as the API sends them.
const TOPICS = [topic(7, "Climate"), KERNEL];

const SAVED: SavedSearch = {
	id: 5,
	name: "Rust",
	query: "rust",
	source_id: null,
};

const ARTICLE: Item = {
	id: 1,
	title: "Le noyau Linux 6.18 améliore la gestion de l'énergie",
	url: "https://feedora.example.com/1",
	author: null,
	published_at: "2026-11-03T09:30:00Z",
	first_seen_at: "2026-11-03T09:45:00Z",
	sources: [
		{ id: 1, title: "Le Monde", comments_url: null, comments_site: null },
	],
	text: "Le noyau consomme moins.",
	content_from: "page",
	text_removed: false,
	page_blocked: null,
	has_feed_text: false,
	lang: "fr",
	expected_seconds: 10,
	read: true,
	starred: false,
	feedback: null,
	summary: null,
	has_discussion: false,
	discussion_summary: null,
	story: [],
};

/** Serves the topics and a saved search, Kernel and Rust each counted 3
    unread and, after the list's marker, 2 new; records the list's queries. */
async function serveTopics(page: Page, topics: Topic[]) {
	const counts = (count: number): Status["unread"] => ({
		stream: 3,
		sources: [],
		saved: [{ id: SAVED.id, count }],
		topics: topics.length ? [{ id: KERNEL.id, count }] : [],
	});
	await serveStatus(page, {}, [], {
		items: [
			{
				id: ARTICLE.id,
				title: ARTICLE.title,
				url: ARTICLE.url,
				sources: [{ id: 1, title: "Le Monde" }],
				published_at: null,
				first_seen_at: new Date().toISOString(),
				read: false,
				starred: false,
				label: null,
				more_sources: 0,
			},
		],
		next_cursor: null,
		newest: "newest-1",
	});
	await page.route(isStatus, (route) => {
		const since = new URL(route.request().url()).searchParams.has("since");
		return route.fulfill({
			json: status({ unread: counts(3), new: since ? counts(2) : null }),
		});
	});
	await page.route("/api/topics", (route) => route.fulfill({ json: topics }));
	await page.route("/api/saved-searches", (route) =>
		route.fulfill({ json: [SAVED] }),
	);
	await page.route(/\/api\/items\/1$/, (route) =>
		route.fulfill({ json: ARTICLE }),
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

test("a topic is a list view in the sidebar", async ({ page, isMobile }) => {
	await page.clock.install();
	const lists = await serveTopics(page, TOPICS);
	await page.goto(`/topic/${KERNEL.id}`);
	await expect(page.getByRole("heading", { name: KERNEL.name })).toBeVisible();
	await expect(page).toHaveTitle(`(3) ${KERNEL.name} · Feedora`);
	// The controls of any list.
	await expect(page.getByRole("radio", { name: "Unread" })).toBeChecked();
	await expect(
		page.getByRole("button", { name: /Mark all as read/ }),
	).toBeVisible();
	await expect
		.poll(() => lists)
		.toContain(`?view=topic&id=${KERNEL.id}&unread=true`);
	// The next poll counts the arrivals after the list's marker.
	await page.clock.runFor(60_000);
	await expect(page.getByRole("status", { name: "New articles" })).toHaveText(
		"2 newRefresh",
	);

	const sidebar = await showSidebar(page, isMobile);
	// Between Starred and Saved searches.
	await expect(sidebar.getByRole("heading")).toHaveText([
		"Topics",
		"Saved searches",
		"Sources",
	]);
	const links = sidebar.getByRole("link", { name: /Climate|Kernel/ });
	await expect(links).toHaveText(["Climate", `${KERNEL.name}3`]);
	const kernel = links.nth(1);
	await expect(kernel).toHaveAttribute("aria-current", "page");
	// One line: the long name ends in "…", with its full name on hover.
	await expect(kernel.getByTitle(KERNEL.name)).toHaveCSS(
		"text-overflow",
		"ellipsis",
	);
	const name = await kernel.getByTitle(KERNEL.name).boundingBox();
	expect(name?.height).toBeLessThan(30);

	await expectAccessibleInBothSchemes(page, { screenshot: "topic" });
});

for (const [path, name] of [
	[`/topic/${KERNEL.id}`, KERNEL.name],
	[`/saved/${SAVED.id}`, SAVED.name],
]) {
	test(`an article opened in ${path} counts the view's unread left`, async ({
		page,
	}) => {
		await page.clock.install();
		await serveTopics(page, TOPICS);
		await page.goto(`${path}/item/1`);
		const reader = page.getByRole("region", { name: "Article", exact: true });
		await expect(reader.getByRole("heading", { level: 2 })).toHaveText(
			ARTICLE.title,
		);
		// 3 unread, less the 2 that arrived after the list was loaded.
		await page.clock.runFor(60_000);
		await expect(reader.getByText("1 left")).toBeVisible();
		await expect(
			reader.getByText(`1 unread article left in ${name}`),
		).toBeAttached();
	});
}

test("no topics, no group", async ({ page, isMobile }) => {
	await serveTopics(page, []);
	await page.goto("/");
	const sidebar = await showSidebar(page, isMobile);
	await expect(sidebar.getByRole("heading")).toHaveText([
		"Saved searches",
		"Sources",
	]);
});
