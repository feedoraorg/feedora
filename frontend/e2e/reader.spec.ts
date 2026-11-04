import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import type { Item, ItemRow, Source } from "../src/lib/apiTypes";
import { serveStatus } from "./status";

// The app targets WCAG 2.2 AA.
const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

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
	{
		id: 2,
		kind: "hn",
		url: "https://news.ycombinator.com/best",
		title: "Hacker News: Best",
		feed_title: "Hacker News: Best",
		custom_title: null,
		text_from: "page",
		status: "active",
		unread: 0,
		error_since: null,
		last_error: null,
	},
];

const TEXT = `Le noyau consomme moins d'énergie en veille.

## Ce qui change

- Un *nouveau* pilote
- [La note de version](https://feedora.example.com/notes) et [un piège](javascript:alert(1))

![Un graphique](https://feedora.example.com/chart.png#feedora-size=640x360)

\`\`\`sh
uname -r
\`\`\`

[▶ Video · youtube.com](https://www.youtube.com/watch?v=abc)

<script>alert("x")</script>
`;

function item(id: number, fields: Partial<Item> = {}): Item {
	return {
		id,
		title: "Le noyau Linux 6.18 améliore la gestion de l'énergie",
		url: `https://feedora.example.com/${id}`,
		author: null,
		published_at: "2026-11-03T09:30:00Z",
		first_seen_at: "2026-11-03T09:45:00Z",
		sources: [
			{ id: 1, title: "Le Monde", comments_url: null },
			{
				id: 2,
				title: "Hacker News: Best",
				comments_url: "https://news.ycombinator.com/item?id=1",
			},
		],
		text: TEXT,
		content_from: "page",
		lang: "fr",
		word_count: 460,
		read: false,
		starred: false,
		feedback: null,
		...fields,
	};
}

function row({ id, title, url, read, starred }: Item): ItemRow {
	return {
		id,
		title,
		url,
		sources: [{ id: 1, title: "Le Monde" }],
		first_seen_at: new Date().toISOString(),
		read,
		starred,
		label: null,
	};
}

/** Serves the list and the articles of `items`, and records state changes. */
async function serveItems(page: Page, items: Item[]) {
	await serveStatus(page, { time_zone: "Europe/Paris" }, SOURCES, {
		items: items.map(row),
		next_cursor: null,
		newest: "newest-1",
	});
	const changes: unknown[] = [];
	await page.route(/\/api\/items\/\d+(\/state)?$/, (route) => {
		const request = route.request();
		const id = Number(/\/items\/(\d+)/.exec(request.url())?.[1]);
		if (request.method() === "PUT") {
			changes.push([id, request.postDataJSON()]);
			return route.fulfill({
				json: { read: true, starred: false, feedback: null },
			});
		}
		const found = items.find((i) => i.id === id);
		return found
			? route.fulfill({ json: found })
			: route.fulfill({
					status: 404,
					contentType: "application/problem+json",
					json: { code: "not_found", detail: "Not found" },
				});
	});
	return changes;
}

function reader(page: Page) {
	return page.getByRole("region", { name: "Article", exact: true });
}

for (const colorScheme of ["light", "dark"] as const) {
	test(`the reader shows the article (${colorScheme})`, async ({ page }) => {
		await page.emulateMedia({ colorScheme });
		await serveItems(page, [item(1)]);
		await page.goto("/item/1");
		const article = reader(page);
		await expect(
			article.getByRole("heading", { level: 2, name: /Le noyau Linux/ }),
		).toHaveAttribute("lang", "fr");
		await expect(article).toContainText("Le Monde· also on Hacker News: Best");
		// 09:30 UTC in the app's time zone.
		await expect(article.locator("time")).toHaveText("Nov 3, 2026, 10:30 AM");
		await expect(article).toContainText("2 min read");
		await expect(
			article.getByRole("link", { name: "Discussion on Hacker News: Best" }),
		).toHaveAttribute("href", "https://news.ycombinator.com/item?id=1");

		const body = article.locator("[lang=fr][dir=auto]").last();
		await expect(
			body.getByRole("heading", { level: 4, name: "Ce qui change" }),
		).toBeVisible();
		const notes = body.getByRole("link", { name: "La note de version" });
		await expect(notes).toHaveAttribute("target", "_blank");
		await expect(notes).toHaveAttribute("rel", "noopener noreferrer");
		await expect(body.getByRole("link", { name: "un piège" })).toHaveCount(0);
		await expect(body).toContainText('<script>alert("x")</script>');
		const image = body.getByRole("img", { name: "Un graphique" });
		await expect(image).toHaveAttribute(
			"src",
			"https://feedora.example.com/chart.png",
		);
		await expect(image).toHaveAttribute("width", "640");
		await expect(image).toHaveAttribute("loading", "lazy");
		await expect(image).toHaveAttribute("referrerpolicy", "no-referrer");
		await expect(
			body.getByRole("link", { name: "Video · youtube.com" }),
		).toHaveAttribute("href", "https://www.youtube.com/watch?v=abc");

		await page.evaluate(() => document.fonts.ready);
		const results = await new AxeBuilder({ page })
			.include('[aria-label="Article"]')
			.withTags(WCAG_TAGS)
			.analyze();
		expect(results.violations).toEqual([]);
	});
}

test("opening an article marks it read, and its row stays dimmed", async ({
	page,
	isMobile,
}) => {
	const changes = await serveItems(page, [
		item(1),
		item(2, { title: "Other" }),
	]);
	await page.goto("/");
	const list = page.getByRole("region", { name: "Articles" });
	await list.getByRole("link", { name: /Le noyau Linux/ }).click();
	await expect(
		reader(page).getByRole("heading", { name: /Le noyau Linux/ }),
	).toBeVisible();
	await expect
		.poll(() => changes)
		.toEqual([[1, { read: true, read_via: "open" }]]);
	if (isMobile) await page.goBack();
	const rows = list.getByRole("link");
	// The read row stays in the Unread list, without its unread dot.
	await expect(rows).toHaveCount(2);
	await expect(rows.nth(0)).not.toHaveAccessibleName(/^Unread /);
	await expect(rows.nth(1)).toHaveAccessibleName(/^Unread Other/);
});

test("an article that is already read isn't marked again", async ({ page }) => {
	const changes = await serveItems(page, [item(1, { read: true })]);
	await page.goto("/item/1");
	await expect(
		reader(page).getByRole("heading", { name: /Le noyau Linux/ }),
	).toBeVisible();
	await page.waitForLoadState("networkidle");
	expect(changes).toEqual([]);
});

test("the reader notes texts that aren't the full article", async ({
	page,
}) => {
	await serveItems(page, [
		item(1, { content_from: "fallback", word_count: 300 }),
		item(2, { content_from: "pdf", text: null, word_count: 0 }),
		item(3, { content_from: "none", text: null, word_count: 0 }),
	]);
	for (const [id, note] of [
		[1, "Shortened version · Open original"],
		[2, "PDF · Open original"],
		[3, "Title only · Open original"],
	] as const) {
		await page.goto(`/item/${id}`);
		await expect(reader(page).getByText(note)).toBeVisible();
		await expect(
			reader(page).getByRole("link", { name: "Open original" }),
		).toHaveAttribute("href", `https://feedora.example.com/${id}`);
	}
});

test("Copy copies a code block", async ({ page, context }) => {
	await context.grantPermissions(["clipboard-read", "clipboard-write"]);
	await serveItems(page, [item(1)]);
	await page.goto("/item/1");
	const copy = reader(page).getByRole("button", { name: "Copy" });
	await copy.click();
	await expect(
		reader(page).getByRole("button", { name: "Copied" }),
	).toBeVisible();
	expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
		"uname -r",
	);
});

test("an article that doesn't exist says so", async ({ page }) => {
	await serveItems(page, []);
	await page.goto("/item/9");
	await expect(reader(page).getByRole("alert")).toHaveText(
		"This no longer exists.",
	);
});
