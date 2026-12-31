// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import type {
	FeedList,
	ListFeed,
	SavedSearch,
	Source,
} from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { listAction } from "./listActions";
import { settled } from "./settled";
import { serveStatus } from "./status";

const KERNEL: SavedSearch = {
	id: 5,
	name: "Kernel",
	query: "linux",
	source_id: null,
};

// A source read from a page: it has no feed of its own.
const WEB: Source = {
	id: 7,
	kind: "web",
	url: "https://lab.example.com/news",
	title: "Lab news",
	feed_title: "Lab news",
	custom_title: null,
	text_from: "page",
	status: "active",
	unread: 0,
	error_since: null,
	last_error: null,
	last_new_at: null,
	icon_url: null,
	fetched: true,
	rules: {
		model: "gpt-5",
		written_at: "2026-11-02T10:00:00Z",
		changed_since: null,
		finds_fewer: false,
		via_browser: false,
		signed_out_since: null,
	},
	text_choice: false,
	category_id: null,
	in_stream: true,
	auto_summaries: false,
	turned_off: false,
	login_refused: false,
};

/** Serves the published feeds as the server keeps them, and records the
    requests that change them. */
async function serveFeeds(page: Page, feeds: ListFeed[] = []) {
	await serveStatus(page);
	await page.route("/api/saved-searches", (route) =>
		route.fulfill({ json: [KERNEL] }),
	);
	const sent: string[] = [];
	let address = 0;
	// Relative, as without FEEDORA_PUBLIC_URL: the app writes the origin.
	const url = () => `/feeds/token${++address}`;
	await page.route("/api/list-feeds", (route) => {
		const request = route.request();
		if (request.method() === "GET") return route.fulfill({ json: feeds });
		const list: FeedList = request.postDataJSON();
		sent.push(`publish ${list.view} ${list.id ?? ""}`.trim());
		const feed: ListFeed = {
			id: feeds.length + 1,
			view: list.view,
			list_id: list.id ?? null,
			name:
				list.view === "saved"
					? KERNEL.name
					: list.view === "source"
						? WEB.title
						: null,
			url: url(),
		};
		feeds = [...feeds, feed];
		return route.fulfill({ json: feed });
	});
	await page.route("/api/list-feeds/*", (route) => {
		const id = Number(new URL(route.request().url()).pathname.split("/")[3]);
		sent.push(`turn off ${id}`);
		feeds = feeds.filter((feed) => feed.id !== id);
		return route.fulfill({ status: 204 });
	});
	await page.route("/api/list-feeds/*/address", (route) => {
		const id = Number(new URL(route.request().url()).pathname.split("/")[3]);
		sent.push(`new address ${id}`);
		feeds = feeds.map((feed) =>
			feed.id === id ? { ...feed, url: url() } : feed,
		);
		return route.fulfill({ json: feeds.find((feed) => feed.id === id) });
	});
	return sent;
}

test("Starred is published, its address copied and turned off from its menu", async ({
	page,
	context,
}) => {
	await context.grantPermissions(["clipboard-read", "clipboard-write"]);
	const sent = await serveFeeds(page);
	await page.goto("/starred");
	await listAction(page, "Feed address…");
	const dialog = page.getByRole("dialog", { name: "Feed address" });
	const publish = dialog.getByRole("switch", { name: "Publish as a feed" });
	await expect(publish).not.toBeChecked();
	await expect(dialog.getByRole("textbox")).toHaveCount(0);
	await publish.press("Space");
	const address = dialog.getByRole("textbox", { name: "Address" });
	await expect(address).toHaveValue(new URL("/feeds/token1", page.url()).href);
	await expect(address).toHaveAttribute("readonly");
	await expect(dialog).toContainText(
		"Anyone with this address can read this list.",
	);
	await settled(page);
	await expectAccessibleInBothSchemes(page, { include: '[role="dialog"]' });
	await dialog.getByRole("button", { name: "Copy", exact: true }).click();
	await expect(page.getByText("Address copied")).toBeVisible();
	expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
		new URL("/feeds/token1", page.url()).href,
	);
	await publish.press("Space");
	await expect(publish).not.toBeChecked();
	await expect(address).toHaveCount(0);
	expect(sent).toEqual(["publish starred", "turn off 1"]);
	await dialog.getByRole("button", { name: "Done" }).click();
	await expect(dialog).toBeHidden();
});

test("a saved search's feed gets a new address", async ({ page }) => {
	const sent = await serveFeeds(page);
	await page.goto(`/saved/${KERNEL.id}`);
	await listAction(page, "Feed address…");
	const dialog = page.getByRole("dialog", { name: "Feed address" });
	await dialog
		.getByRole("switch", { name: "Publish as a feed" })
		.press("Space");
	const address = dialog.getByRole("textbox", { name: "Address" });
	await expect(address).toHaveValue(new URL("/feeds/token1", page.url()).href);
	await dialog.getByRole("button", { name: "New address" }).click();
	await expect(address).toHaveValue(new URL("/feeds/token2", page.url()).href);
	await expect(
		page.getByText("The old address no longer works."),
	).toBeVisible();
	expect(sent).toEqual([`publish saved ${KERNEL.id}`, "new address 1"]);
});

test("a source read from a page is published; one with a feed is not", async ({
	page,
}) => {
	const sent = await serveFeeds(page);
	const RSS: Source = {
		...WEB,
		id: 8,
		kind: "rss",
		title: "Blog",
		rules: null,
		text_choice: true,
		category_id: null,
		in_stream: true,
		auto_summaries: false,
		turned_off: false,
		login_refused: false,
	};
	await page.route("/api/sources", (route) =>
		route.fulfill({ json: [WEB, RSS] }),
	);
	await page.goto(`/source/${WEB.id}`);
	await listAction(page, "Feed address…");
	const dialog = page.getByRole("dialog", { name: "Feed address" });
	await dialog
		.getByRole("switch", { name: "Publish as a feed" })
		.press("Space");
	await expect(dialog.getByRole("textbox", { name: "Address" })).toHaveValue(
		new URL("/feeds/token1", page.url()).href,
	);
	expect(sent).toEqual([`publish source ${WEB.id}`]);
	await dialog.getByRole("button", { name: "Done" }).click();
	await page.goto(`/source/${RSS.id}`);
	await page
		.getByRole("region", { name: "Articles" })
		.getByRole("button", { name: "List actions" })
		.click();
	await expect(
		page.getByRole("menuitem", { name: "Source details" }),
	).toBeVisible();
	await expect(
		page.getByRole("menuitem", { name: "Feed address…" }),
	).toHaveCount(0);
});

test("Settings › Account lists the published feeds to turn off", async ({
	page,
}) => {
	const sent = await serveFeeds(page, [
		{
			id: 1,
			view: "starred",
			list_id: null,
			name: null,
			url: "https://feedora.example.com/feeds/a",
		},
		{
			id: 2,
			view: "saved",
			list_id: KERNEL.id,
			name: KERNEL.name,
			url: "https://feedora.example.com/feeds/b",
		},
	]);
	await page.route("/api/account", (route) =>
		route.fulfill({ json: { username: "Reader" } }),
	);
	await page.goto("/settings#account");
	const feeds = page.getByRole("region", { name: "Published feeds" });
	await expect(feeds).toContainText("Starred");
	await expect(feeds).toContainText("Kernel");
	await settled(page);
	await expectAccessibleInBothSchemes(page);
	await feeds.getByRole("button", { name: "Turn off" }).first().click();
	await expect(feeds).not.toContainText("Starred");
	expect(sent).toEqual(["turn off 1"]);
	await feeds.getByRole("button", { name: "Turn off" }).click();
	await expect(page.getByText("No list is published yet")).toBeVisible();
});
