// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import type { Source, Status, SupportedSiteRow } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { settled } from "./settled";
import { serveStatus } from "./status";

const SITES: SupportedSiteRow[] = [
	{
		id: "feeds",
		name: "Feeds and podcasts",
		group: "any",
		kind: "rss",
		example: "example.com/feed.xml",
		docs: "supported-sites/#feeds-and-podcasts",
		turned_off: false,
	},
	{
		id: "youtube",
		name: "YouTube",
		group: "direct",
		kind: "youtube",
		example: "youtube.com/@name",
		docs: "supported-sites/#youtube",
		turned_off: false,
	},
	{
		id: "x",
		name: "X",
		group: "best_effort",
		kind: "x",
		example: "x.com/name",
		docs: "supported-sites/#x",
		turned_off: true,
	},
	{
		id: "reddit",
		name: "Reddit",
		group: "best_effort",
		kind: "web",
		example: "reddit.com/r/name",
		docs: "supported-sites/#reddit",
		turned_off: false,
	},
	{
		id: "signed_in",
		name: "Sites that need a sign-in",
		group: "browser",
		kind: "web",
		example: "example.com/members",
		docs: "signed-in-browser/",
		turned_off: false,
	},
	{
		id: "mail",
		name: "Email newsletters",
		group: "mailbox",
		kind: "mail",
		example: "imaps://user:password@imap.example.com/Folder",
		docs: "email-newsletters/",
		turned_off: false,
	},
];

const SOURCE: Source = {
	id: 1,
	kind: "x",
	url: "https://x.com/name",
	title: "Name on X",
	feed_title: "Name on X",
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
	text_choice: false,
	category_id: null,
	in_stream: true,
	auto_summaries: false,
	turned_off: true,
	login_refused: false,
};

async function serve(page: Page, fields: Partial<Status> = {}) {
	await serveStatus(page, fields, [SOURCE]);
	await page.route("/api/sources", (route) =>
		route.fulfill({ json: [SOURCE] }),
	);
	await page.route("/api/sources/supported", (route) =>
		route.fulfill({ json: SITES }),
	);
}

const sites = (page: Page) =>
	page.getByRole("dialog", { name: "Supported sites" });
const row = (page: Page, name: string) =>
	sites(page)
		.getByRole("listitem")
		.filter({ has: page.getByText(name, { exact: true }) });

async function openFromAddSource(page: Page) {
	await page.goto("/sources");
	await page.getByRole("button", { name: "Add source" }).first().click();
	await page.getByRole("textbox", { name: "Address" }).fill("x.com/na");
	await page.getByRole("button", { name: "Supported sites" }).click();
	await expect(row(page, "YouTube")).toBeVisible();
}

test("Supported sites opens over Add source, and Back keeps what was typed", async ({
	page,
}) => {
	await serve(page);
	await openFromAddSource(page);
	await expect(sites(page).getByRole("heading", { level: 3 })).toHaveText([
		"Any site",
		"Read directly",
		"Best effort",
		"Through the signed-in browser",
		"Your mailbox",
	]);
	await expect(row(page, "X")).toContainText("Turned off in this version");
	await expect(row(page, "YouTube")).toContainText("youtube.com/@name");
	await expect(
		row(page, "YouTube").getByRole("link", { name: "Documentation: YouTube" }),
	).toHaveAttribute(
		"href",
		"https://feedora.org/docs/supported-sites/#youtube",
	);
	// Without a browser to sign in with, the documentation says how to add one.
	await expect(
		row(page, "Sites that need a sign-in").getByRole("link"),
	).toHaveAttribute("href", "https://feedora.org/docs/signed-in-browser/");
	await settled(page);
	await expectAccessibleInBothSchemes(page);

	const filter = sites(page).getByRole("searchbox");
	await filter.fill("tube");
	await expect(sites(page).getByRole("listitem")).toHaveCount(1);
	await filter.fill("nowhere");
	await expect(sites(page).getByRole("status")).toHaveText(
		"No source matches.",
	);

	await page.goBack();
	await expect(sites(page)).toBeHidden();
	await expect(page.getByRole("textbox", { name: "Address" })).toHaveValue(
		"x.com/na",
	);
	await expect(
		page.getByRole("button", { name: "Supported sites" }),
	).toBeFocused();
});

test("a site read by the signed-in browser leads to its setting once set up", async ({
	page,
}) => {
	await serve(page, { browser: "ready" });
	await openFromAddSource(page);
	await expect(row(page, "Reddit").getByRole("link")).toHaveAttribute(
		"href",
		"https://feedora.org/docs/supported-sites/#reddit",
	);
	await row(page, "Sites that need a sign-in")
		.getByRole("link", { name: "Signed-in browser" })
		.click();
	await expect(page).toHaveURL(/\/settings#browser$/);
	await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("the notice of a source turned off opens the supported sites", async ({
	page,
}) => {
	await serve(page);
	await page.goto("/sources/1");
	await page
		.getByRole("region", { name: "Source problem" })
		.getByRole("button", { name: "Supported sites" })
		.click();
	await expect(row(page, "X")).toBeVisible();
	await sites(page).getByRole("button", { name: "Close" }).click();
	await expect(sites(page)).toBeHidden();
});
