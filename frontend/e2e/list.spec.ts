import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, type Request, test } from "@playwright/test";
import type { ItemPage, ItemRow, Source } from "../src/lib/apiTypes";
import { isStatus, serveStatus, status } from "./status";

// The app targets WCAG 2.2 AA.
const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

const MINUTE = 60_000;

const SOURCES: Source[] = [
	{
		id: 1,
		kind: "rss",
		url: "https://feedora.example.com/feed",
		title: "Le Monde",
		feed_title: "Le Monde",
		custom_title: null,
		text_from: "page",
		status: "active",
		unread: 0,
		error_since: null,
		last_error: null,
	},
];

function row(id: number, fields: Partial<ItemRow> = {}): ItemRow {
	return {
		id,
		title: `Article ${id}`,
		url: `https://feedora.example.com/${id}`,
		sources: [{ id: 1, title: "Le Monde" }],
		first_seen_at: new Date(Date.now() - id * 7 * MINUTE).toISOString(),
		read: false,
		starred: false,
		label: null,
		...fields,
	};
}

function itemPage(items: ItemRow[], fields: Partial<ItemPage> = {}): ItemPage {
	return { items, next_cursor: null, newest: "newest-1", ...fields };
}

const ROWS = [
	row(1, {
		title: "Le noyau Linux 6.18 améliore la gestion de l'énergie",
		sources: [
			{ id: 1, title: "Le Monde" },
			{ id: 2, title: "Hacker News: Best" },
		],
	}),
	row(2, { title: "A formal model of HTTP caching semantics", label: "pdf" }),
	row(3, { title: "What is your backup strategy?", read: true, starred: true }),
	row(4, { title: "Show HN: a tiny Markdown renderer", label: "title_only" }),
];

/** Serves the list from `answer`, and records its requests. */
async function serveList(
	page: Page,
	answer: (query: URLSearchParams) => ItemPage,
) {
	const requests: URLSearchParams[] = [];
	await serveStatus(page, {}, SOURCES);
	await page.route(
		(url) => url.pathname === "/api/items",
		(route) => {
			const query = new URL(route.request().url()).searchParams;
			requests.push(query);
			return route.fulfill({ json: answer(query) });
		},
	);
	return requests;
}

function list(page: Page) {
	return page.getByRole("region", { name: "Articles" });
}

function filter(page: Page) {
	return page.getByRole("radiogroup", { name: "Show" });
}

for (const colorScheme of ["light", "dark"] as const) {
	test(`the list shows each article's state (${colorScheme})`, async ({
		page,
	}) => {
		await page.emulateMedia({ colorScheme });
		const requests = await serveList(page, () => itemPage(ROWS));
		await page.goto("/");
		const links = list(page).getByRole("link");
		await expect(links).toHaveCount(4);
		await expect(links.nth(0)).toHaveAccessibleName(
			"Unread Le noyau Linux 6.18 améliore la gestion de l'énergie Le Monde +1 source 7 min",
		);
		await expect(links.nth(1)).toHaveAccessibleName(/ PDF$/);
		await expect(links.nth(2)).toHaveAccessibleName(
			/^What is your backup strategy\? .* Starred$/,
		);
		await expect(links.nth(3)).toHaveAccessibleName(/ Title only$/);
		// The boot script's request served the first page.
		expect(requests.map(String)).toEqual(["view=stream&unread=true"]);

		await page.evaluate(() => document.fonts.ready);
		const results = await new AxeBuilder({ page })
			.withTags(WCAG_TAGS)
			.analyze();
		expect(results.violations).toEqual([]);
	});
}

test("opening an article marks its row as current", async ({
	page,
	isMobile,
}) => {
	await serveList(page, () => itemPage(ROWS));
	await page.goto("/");
	await list(page)
		.getByRole("link", { name: /HTTP caching/ })
		.click();
	await expect(page).toHaveURL("/item/2");
	// The phone shows the reader instead of the list.
	const row = page.getByRole("link", {
		name: /HTTP caching/,
		includeHidden: isMobile,
	});
	await expect(row).toHaveAttribute("aria-current", "page");
	if (isMobile) await expect(list(page)).toBeHidden();
	else await expect(row).toBeVisible();
});

test("Unread | All is remembered per view on this device", async ({ page }) => {
	const requests = await serveList(page, () => itemPage(ROWS));
	const last = () => String(requests.at(-1));
	await page.goto("/source/1");
	await expect(
		filter(page).getByRole("radio", { name: "Unread" }),
	).toBeChecked();
	expect(last()).toBe("view=source&id=1&unread=true");

	await filter(page).getByRole("radio", { name: "All" }).click();
	await expect.poll(last).toBe("view=source&id=1");
	await page.reload();
	await expect(filter(page).getByRole("radio", { name: "All" })).toBeChecked();
	expect(last()).toBe("view=source&id=1");

	// Other views keep their own choice; Starred has none.
	await page.goto("/");
	await expect(
		filter(page).getByRole("radio", { name: "Unread" }),
	).toBeChecked();
	await page.goto("/starred");
	await expect(list(page).getByRole("link")).toHaveCount(4);
	expect(last()).toBe("view=starred");
	await expect(filter(page)).toHaveCount(0);
});

test("an empty Unread list is all caught up, with a way to All", async ({
	page,
}) => {
	await serveList(page, (query) => itemPage(query.has("unread") ? [] : ROWS));
	await page.goto("/");
	await expect(list(page)).toContainText("All caught up");
	await list(page).getByRole("button", { name: "Show all articles" }).click();
	await expect(filter(page).getByRole("radio", { name: "All" })).toBeChecked();
	await expect(list(page).getByRole("link")).toHaveCount(4);
});

test("the next 50 articles load near the end of the list", async ({ page }) => {
	const first = Array.from({ length: 50 }, (_, i) => row(i + 1));
	await serveList(page, (query) =>
		query.get("cursor") === "page-2"
			? itemPage([row(51), row(52)])
			: itemPage(first, { next_cursor: "page-2" }),
	);
	await page.goto("/");
	await expect(list(page).getByRole("link")).toHaveCount(50);
	await list(page)
		.getByRole("link", { name: /Article 50\b/ })
		.scrollIntoViewIfNeeded();
	await expect(list(page).getByRole("link")).toHaveCount(52);
});

test('"N new" overlays the list until Refresh loads them', async ({ page }) => {
	await page.clock.install();
	let newest = "newest-1";
	let rows = ROWS;
	await serveList(page, () => itemPage(rows, { newest }));
	const since: (string | null)[] = [];
	await page.route(isStatus, (route) => {
		const query = new URL(route.request().url()).searchParams;
		since.push(query.get("since"));
		const arrived = query.get("since") === newest ? 0 : 2;
		return route.fulfill({
			json: status({
				newest,
				new: query.has("since")
					? { stream: arrived, sources: [{ id: 1, count: arrived }] }
					: null,
			}),
		});
	});
	await page.goto("/");
	await expect(list(page).getByRole("link")).toHaveCount(4);
	const banner = page.getByRole("status", { name: "New articles" });
	await expect(banner).toBeEmpty();

	// Two articles arrive; the next poll counts them, the rows stay.
	newest = "newest-2";
	rows = [row(10, { title: "Fresh" }), row(11, { title: "Fresher" }), ...ROWS];
	const top = await list(page).getByRole("link").first().boundingBox();
	await page.clock.runFor(60_000);
	await expect(banner).toHaveText("2 newRefresh");
	expect(since).toEqual([null, "newest-1"]);
	expect(await list(page).getByRole("link").first().boundingBox()).toEqual(top);

	const loaded = page.waitForRequest((request: Request) =>
		request.url().includes("/api/items"),
	);
	await banner.getByRole("button", { name: "Refresh" }).click();
	await loaded;
	await expect(list(page).getByRole("link")).toHaveCount(6);
	await expect(banner).toBeEmpty();
	await page.clock.runFor(60_000);
	await expect.poll(() => since.at(-1)).toBe("newest-2");
	await expect(banner).toBeEmpty();
});
