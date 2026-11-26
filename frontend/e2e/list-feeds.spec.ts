import { expect, type Page, test } from "@playwright/test";
import type { FeedList, ListFeed, SavedSearch } from "../src/lib/apiTypes";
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

/** Serves the published feeds as the server keeps them, and records the
    requests that change them. */
async function serveFeeds(page: Page, feeds: ListFeed[] = []) {
	await serveStatus(page);
	await page.route("/api/saved-searches", (route) =>
		route.fulfill({ json: [KERNEL] }),
	);
	const sent: string[] = [];
	let address = 0;
	const url = () => `https://feedora.example.com/feeds/token${++address}`;
	await page.route("/api/list-feeds", (route) => {
		const request = route.request();
		if (request.method() === "GET") return route.fulfill({ json: feeds });
		const list: FeedList = request.postDataJSON();
		sent.push(`publish ${list.view} ${list.id ?? ""}`.trim());
		const feed: ListFeed = {
			id: feeds.length + 1,
			view: list.view,
			list_id: list.id ?? null,
			name: list.view === "saved" ? KERNEL.name : null,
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
	await expect(address).toHaveValue("https://feedora.example.com/feeds/token1");
	await expect(address).toHaveAttribute("readonly");
	await expect(dialog).toContainText(
		"Anyone with this address can read this list.",
	);
	await settled(page);
	await expectAccessibleInBothSchemes(page, { include: '[role="dialog"]' });
	await dialog.getByRole("button", { name: "Copy", exact: true }).click();
	await expect(page.getByText("Address copied")).toBeVisible();
	expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
		"https://feedora.example.com/feeds/token1",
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
	await expect(address).toHaveValue("https://feedora.example.com/feeds/token1");
	await dialog.getByRole("button", { name: "New address" }).click();
	await expect(address).toHaveValue("https://feedora.example.com/feeds/token2");
	await expect(
		page.getByText("The old address no longer works."),
	).toBeVisible();
	expect(sent).toEqual([`publish saved ${KERNEL.id}`, "new address 1"]);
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
