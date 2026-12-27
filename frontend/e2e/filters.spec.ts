// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import type { HiddenItem, HiddenPage } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { DEFAULT_RULE, serveStatus } from "./status";

const HOUR = 60 * 60 * 1000;

function hidden(id: number, fields: Partial<HiddenItem> = {}): HiddenItem {
	return {
		id,
		title: `Hidden article ${id}`,
		url: `https://feedora.example.com/articles/${id}`,
		sources: [{ id: 2, title: "Le Monde" }],
		hidden_at: new Date(Date.now() - id * HOUR).toISOString(),
		rule_id: DEFAULT_RULE.id,
		...fields,
	};
}

/** Serves Recently hidden as the backend does, `first` then `second` as the
    next page, and records the articles restored; `failing` refuses to
    restore. */
async function serveHidden(
	page: Page,
	first: HiddenItem[],
	second: HiddenItem[],
	{ failing = false } = {},
) {
	let restored: number[] = [];
	const left = (items: HiddenItem[]) =>
		items.filter((item) => !restored.includes(item.id));
	await serveStatus(page, { time_zone: "Europe/Paris" });
	await page.route(
		(url) => url.pathname === "/api/filters/hidden",
		(route) => {
			const cursor = new URL(route.request().url()).searchParams.get("cursor");
			const total = left(first).length + left(second).length;
			const json: HiddenPage =
				cursor === "next"
					? { items: left(second), next_cursor: null, total }
					: {
							items: left(first),
							next_cursor: second.length ? "next" : null,
							total,
						};
			return route.fulfill({ json });
		},
	);
	await page.route(
		(url) => /^\/api\/items\/\d+\/restore$/.test(url.pathname),
		(route) => {
			if (route.request().method() !== "POST") return route.fallback();
			if (failing) {
				return route.fulfill({
					status: 500,
					contentType: "application/problem+json",
					json: { code: "internal_error", detail: "Internal error" },
				});
			}
			restored = [...restored, Number(route.request().url().split("/").at(-2))];
			return route.fulfill({ status: 204 });
		},
	);
	return () => restored;
}

function recentlyHidden(page: Page) {
	return page.getByRole("region", { name: "Recently hidden" });
}

test("Recently hidden lists each article with its source, rule and time", async ({
	page,
}) => {
	await serveHidden(
		page,
		[hidden(1), hidden(2, { rule_id: null, sources: [] })],
		[],
	);
	await page.goto("/settings#sources");
	const rows = recentlyHidden(page).getByRole("listitem");
	await expect(rows).toHaveCount(2);
	await expect(rows.first()).toContainText("Hidden article 1");
	await expect(rows.first()).toContainText("Le Monde");
	await expect(rows.first()).toContainText("Too old when first seen");
	await expect(rows.first()).toContainText("1 hr");
	await expect(rows.nth(1)).toContainText("A deleted rule");
	const link = rows.first().getByRole("link", { name: "Hidden article 1" });
	await expect(link).toHaveAttribute(
		"href",
		"https://feedora.example.com/articles/1",
	);
	await expect(link).toHaveAttribute("target", "_blank");
});

test("Restore takes the article out and moves the focus to the next one", async ({
	page,
}) => {
	const restored = await serveHidden(page, [hidden(1), hidden(2)], []);
	await page.goto("/settings#sources");
	const section = recentlyHidden(page);
	await section.getByRole("button", { name: "Restore" }).first().press("Enter");
	await expect(section.getByRole("listitem")).toHaveCount(1);
	expect(restored()).toEqual([1]);
	const next = section.getByRole("button", { name: "Restore" });
	await expect(next).toBeFocused();
	await next.press("Enter");
	await expect(section.getByText("No article was hidden")).toBeFocused();
	expect(restored()).toEqual([1, 2]);
});

test("restoring the last row moves the focus to the one before", async ({
	page,
}) => {
	await serveHidden(page, [hidden(1), hidden(2)], []);
	await page.goto("/settings#sources");
	const section = recentlyHidden(page);
	await section.getByRole("button", { name: "Restore" }).last().press("Enter");
	await expect(section.getByRole("listitem")).toHaveCount(1);
	await expect(section.getByRole("button", { name: "Restore" })).toBeFocused();
	await expect(page.getByText("Article restored")).toBeVisible();
});

test("a refused restore keeps the row and says so", async ({ page }) => {
	await serveHidden(page, [hidden(1)], [], { failing: true });
	await page.goto("/settings#sources");
	const section = recentlyHidden(page);
	const button = section.getByRole("button", { name: "Restore" });
	await button.press("Enter");
	await expect(page.getByText("Couldn't restore the article.")).toBeVisible();
	await expect(section.getByRole("listitem")).toHaveCount(1);
	await expect(button).toBeFocused();
});

test("restoring every loaded row still offers the next page", async ({
	page,
}) => {
	await serveHidden(page, [hidden(1)], [hidden(2)]);
	await page.goto("/settings#sources");
	const section = recentlyHidden(page);
	await section.getByRole("button", { name: "Restore" }).press("Enter");
	await expect(section.getByText("No article was hidden")).toHaveCount(0);
	const more = section.getByRole("button", { name: "Show more" });
	await expect(more).toBeFocused();
	await more.press("Enter");
	await expect(section.getByRole("listitem")).toContainText("Hidden article 2");
	// The first of the rows it loaded, not the 11th.
	await expect(section.getByRole("listitem")).toBeFocused();
});

test("Show more loads the next page", async ({ page }) => {
	await serveHidden(page, [hidden(1)], [hidden(2)]);
	await page.goto("/settings#sources");
	const section = recentlyHidden(page);
	await section.getByRole("button", { name: "Show more" }).click();
	await expect(section.getByRole("listitem")).toHaveCount(2);
	await expect(section.getByRole("button", { name: "Show more" })).toHaveCount(
		0,
	);
});

test("Recently hidden shows 10, then loads the next page once the loaded rows run out", async ({
	page,
}) => {
	const ids = (from: number, count: number) =>
		Array.from({ length: count }, (_, n) => hidden(from + n));
	await serveHidden(page, ids(1, 50), ids(51, 15));
	await page.goto("/settings#sources");
	const section = recentlyHidden(page);
	const rows = section.getByRole("listitem");
	await expect(rows).toHaveCount(10);
	const more = section.getByRole("button", { name: "Show more" });
	await expect(more).toHaveAccessibleDescription("10 of 65");
	await more.click();
	await expect(rows).toHaveCount(60);
	await expect(more).toHaveAccessibleDescription("60 of 65");
	// A restore counts one fewer.
	await rows.first().getByRole("button", { name: "Restore" }).click();
	await expect(more).toHaveAccessibleDescription("60 of 64");
	await more.click();
	await expect(rows).toHaveCount(64);
	await expect(more).toHaveCount(0);
});

for (const [layout, size] of Object.entries({
	desktop: { width: 1280, height: 800 },
	phone: { width: 412, height: 800 },
})) {
	test(`Recently hidden has no accessibility violations on the ${layout}`, async ({
		page,
		isMobile,
	}) => {
		// Checked on its device: a desktop has a mouse, a phone a touch screen.
		test.skip(isMobile === (layout === "desktop"), "checked on its device");
		await page.setViewportSize(size);
		await serveHidden(page, [hidden(1), hidden(2)], [hidden(3)]);
		await page.goto("/settings#sources");
		await expect(recentlyHidden(page).getByRole("listitem")).toHaveCount(2);
		await expectAccessibleInBothSchemes(page);
	});
}
