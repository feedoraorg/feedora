// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "@playwright/test";
import type { Source } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { listAction } from "./listActions";
import { settled } from "./settled";
import { serveStatus } from "./status";

const SOURCE: Source = {
	id: 1,
	kind: "rss",
	url: "https://feedora.example.com/feed/1",
	title: "Le Monde",
	feed_title: "Le Monde",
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
	in_stream: true,
	auto_summaries: false,
	text_choice: true,
	turned_off: false,
	login_refused: false,
};

test("Summarize new articles automatically is off in Source details, and saves at once", async ({
	page,
}) => {
	// Served as saved, so the list fetched again after the change has it.
	const sources = [SOURCE];
	await serveStatus(page, {}, sources);
	const sent: unknown[] = [];
	await page.route("/api/sources/1", (route) => {
		sent.push(route.request().postDataJSON());
		sources[0] = { ...SOURCE, ...route.request().postDataJSON() };
		return route.fulfill({ json: sources[0] });
	});
	await page.goto("/source/1");
	await listAction(page, "Source details");
	const toggle = page.getByRole("switch", {
		name: "Summarize new articles automatically",
	});
	await expect(toggle).not.toBeChecked();
	await expect(
		page.getByText(
			"up to the daily limit in Settings. Each one is a paid call.",
		),
	).toBeVisible();
	await toggle.press("Space");
	await expect(toggle).toBeChecked();
	await expect.poll(() => sent).toEqual([{ auto_summaries: true }]);
	await settled(page);
	await expectAccessibleInBothSchemes(page, {
		screenshot: "source-auto-summaries",
	});
});

test("the switch says when it waits for a text model", async ({ page }) => {
	await serveStatus(page, { topic_suggestions: null }, [
		{ ...SOURCE, auto_summaries: true },
	]);
	await page.goto("/source/1");
	await listAction(page, "Source details");
	await expect(
		page.getByText("Waits for a Text generation model:"),
	).toBeVisible();
});
