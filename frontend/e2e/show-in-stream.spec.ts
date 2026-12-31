// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import type { Source } from "../src/lib/apiTypes";
import { listAction } from "./listActions";
import { serveStatus } from "./status";

function source(id: number, title: string, in_stream: boolean): Source {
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
		category_id: null,
		in_stream,
		auto_summaries: false,
		text_choice: true,
		turned_off: false,
		login_refused: false,
	};
}

const SOURCES = [source(1, "Le Monde", true), source(2, "Busy wire", false)];

async function showSidebar(page: Page, isMobile: boolean) {
	if (isMobile)
		await page.getByRole("button", { name: "Show sidebar" }).click();
	return page.getByRole("navigation", { name: "Sources and views" });
}

test("a source left out of Stream says so in the sidebar", async ({
	page,
	isMobile,
}) => {
	await serveStatus(page, {}, SOURCES);
	await page.goto("/");
	const sidebar = await showSidebar(page, isMobile);
	await expect(
		sidebar
			.getByRole("link", { name: /Busy wire/ })
			.getByRole("img", { name: "Not in Stream" }),
	).toBeVisible();
	await expect(
		sidebar
			.getByRole("link", { name: /Le Monde/ })
			.getByRole("img", { name: "Not in Stream" }),
	).toHaveCount(0);
});

test("Show in Stream in Source details saves at once", async ({ page }) => {
	// Served as saved, so the list fetched again after the change has it.
	const sources = [...SOURCES];
	await serveStatus(page, {}, sources);
	const sent: unknown[] = [];
	await page.route("/api/sources/1", (route) => {
		sent.push(route.request().postDataJSON());
		sources[0] = source(1, "Le Monde", false);
		return route.fulfill({ json: sources[0] });
	});
	await page.goto("/source/1");
	await listAction(page, "Source details");
	const toggle = page.getByRole("switch", { name: "Show in Stream" });
	await expect(toggle).toBeChecked();
	await toggle.press("Space");
	await expect(toggle).not.toBeChecked();
	await expect.poll(() => sent).toEqual([{ in_stream: false }]);
});

test("while a source is left out, a digest's From says Stream", async ({
	page,
}) => {
	await serveStatus(page, {}, SOURCES);
	await page.goto("/digests");
	await page.getByRole("button", { name: "New digest" }).click();
	const form = page.getByRole("dialog", { name: "New digest" });
	await expect(form.getByRole("button", { name: /From/ })).toContainText(
		"Stream",
	);
	await expect(form.getByRole("button", { name: /From/ })).not.toContainText(
		"all sources",
	);
});
