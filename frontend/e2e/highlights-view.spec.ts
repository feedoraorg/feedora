// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import type { HighlightRow, Item } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { serveStatus } from "./status";

const FILLER = Array.from(
	{ length: 40 },
	(_, n) => `Paragraph ${n + 1} says little about the kernel.`,
).join("\n\n");

function article(id: number, title: string, end: string): Item {
	return {
		id,
		title,
		url: `https://feedora.example.com/${id}`,
		author: null,
		published_at: "2026-11-03T09:30:00Z",
		first_seen_at: "2026-11-03T09:45:00Z",
		listed_at: "2026-11-03T09:30:00Z",
		sources: [{ id: 1, title: "LWN", comments_url: null, comments_site: null }],
		text: `${title}.\n\n${FILLER}\n\n${end}`,
		content_from: "page",
		text_removed: false,
		page_blocked: null,
		has_feed_text: false,
		own_text: false,
		media: null,
		lang: "en",
		expected_seconds: 60,
		read: true,
		starred: false,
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

function row(id: number, itemId: number, quote: string, note: string | null) {
	return {
		id,
		item_id: itemId,
		quote,
		prefix: "",
		suffix: "",
		start: 0,
		note,
		created_at: "2026-12-12T10:00:00Z",
		title: `Article ${itemId}`,
		source: "LWN",
	} satisfies HighlightRow;
}

const ROWS = [
	row(3, 1, "the driver lands at last", "Check the LTS"),
	row(2, 2, "energy saved when idle", null),
	row(1, 1, "Paragraph 2 says little", null),
];

async function serve(page: Page) {
	await serveStatus(page, { highlights: ROWS.length });
	const queries: string[] = [];
	let rows = ROWS;
	await page.route(
		(url) => url.pathname === "/api/highlights",
		(route) => {
			const q = new URL(route.request().url()).searchParams.get("q") ?? "";
			queries.push(q);
			const words = q.toLowerCase().split(/\s+/).filter(Boolean);
			route.fulfill({
				json: {
					highlights: rows.filter((each) =>
						words.every((word) => each.quote.includes(word)),
					),
					next_cursor: null,
				},
			});
		},
	);
	for (const id of [1, 2]) {
		const own = ROWS.filter((each) => each.item_id === id).map(
			({ title: _, source: __, ...highlight }) => highlight,
		);
		const item = {
			...article(id, `Article ${id}`, `At the end, ${ROWS[id - 1]?.quote}.`),
			highlights: own,
		};
		await page.route(`/api/items/${id}`, (route) =>
			route.fulfill({ json: item }),
		);
	}
	await page.route(/\/api\/highlights\/\d+$/, (route) => {
		const id = Number(route.request().url().split("/").at(-1));
		rows = rows.filter((each) => each.id !== id);
		return route.fulfill({ status: 204 });
	});
	return queries;
}

test("the sidebar's Highlights lists every highlight, and searches them", async ({
	page,
	isMobile,
}) => {
	const queries = await serve(page);
	await page.goto("/");
	if (isMobile)
		await page.getByRole("button", { name: "Show sidebar" }).click();
	const link = page.getByRole("link", { name: /Highlights/ });
	await expect(link).toContainText("3");
	await link.click();
	await expect(page).toHaveURL(/\/highlights$/);
	const list = page.getByRole("region", { name: "Articles" });
	const rows = list.getByRole("link");
	await expect(rows).toHaveCount(3);
	await expect(rows.first()).toContainText("the driver lands at last");
	await expect(rows.first()).toContainText("Check the LTS");
	await expect(rows.first()).toContainText("Article 1");
	if (!isMobile) await expectAccessibleInBothSchemes(page);

	await list
		.getByRole("searchbox", { name: "Search highlights" })
		.fill("energy");
	await expect(rows).toHaveCount(1);
	await expect(page).toHaveURL(/\/highlights\?q=energy$/);
	expect(queries).toContain("energy");
	await list.getByRole("searchbox").fill("nothing like it");
	await expect(
		list.getByText("No highlights have all these words."),
	).toBeVisible();
});

test("a long web address in a note wraps within its row", async ({ page }) => {
	await serve(page);
	const note = `https://feedora.example.com/${"path".repeat(60)}`;
	await page.route(
		(url) => url.pathname === "/api/highlights",
		(route) =>
			route.fulfill({
				json: { highlights: [{ ...ROWS[0], note }], next_cursor: null },
			}),
	);
	await page.goto("/highlights");
	await expect(page.getByText(note)).toBeVisible();
	const list = page.getByRole("region", { name: "Articles" });
	expect(
		await list.evaluate((pane) => pane.scrollWidth - pane.clientWidth),
	).toBe(0);
});

test("a row opens its article at the highlight, and Next follows the rows", async ({
	page,
}) => {
	await serve(page);
	await page.goto("/highlights");
	await page.getByRole("link", { name: /the driver lands at last/ }).click();
	await expect(page).toHaveURL(/\/highlights\/item\/1$/);
	const reader = page.getByRole("region", { name: "Article", exact: true });
	await expect(reader.getByText(/the driver lands at last/)).toBeInViewport();

	await page.getByRole("button", { name: "Next article" }).click();
	await expect(page).toHaveURL(/\/highlights\/item\/2$/);
});

test("a highlight removed in the reader leaves the view at once", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, "the list is behind the reader on a phone");
	await serve(page);
	await page.goto("/highlights");
	await page.getByRole("link", { name: /energy saved when idle/ }).click();
	const reader = page.getByRole("region", { name: "Article", exact: true });
	await expect(reader.getByText(/energy saved when idle/)).toBeInViewport();
	await page.getByRole("button", { name: "More actions" }).click();
	await page.getByRole("menuitem", { name: "Highlights (1)" }).click();
	await expect(page.getByRole("dialog", { name: "Highlights" })).toBeVisible();
	await page.keyboard.press("Escape");
	// Its bar: a click on it.
	const box = await page.evaluate(() => {
		const painted = CSS.highlights.get("feedora-highlight");
		const range = painted && ([...painted][0] as Range | undefined);
		const rect = range?.getClientRects()[0];
		return rect && { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 };
	});
	if (!box) throw new Error("not painted");
	await page.mouse.click(box.x, box.y);
	await page
		.getByRole("toolbar", { name: "Highlight" })
		.getByRole("button", { name: "Remove" })
		.click();
	await expect(
		page
			.getByRole("region", { name: "Articles" })
			.getByText("energy saved when idle"),
	).toHaveCount(0);
});
