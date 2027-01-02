// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import type { OfflineRow } from "../src/lib/apiTypes";
import { libraryFacts, offlineRow, serveLibrary, turnOn } from "./library";
import { serveStatus } from "./status";

// The articles kept on the device (features/offline/library.ts), over an API
// the tests answer.

/** The texts kept, by id. */
const keptTexts = (page: Page) =>
	page.evaluate(async () => {
		// Opening it would make it, empty.
		const made = await indexedDB.databases();
		if (!made.some(({ name }) => name === "feedora")) return {};
		const db = await new Promise<IDBDatabase>((resolve, reject) => {
			const request = indexedDB.open("feedora");
			request.onsuccess = () => resolve(request.result);
			request.onerror = () => reject(request.error);
		});
		const articles = db.transaction("articles").objectStore("articles");
		const request = articles.getAll();
		return new Promise<Record<number, string>>((resolve) => {
			request.onsuccess = () => {
				db.close();
				resolve(
					Object.fromEntries(request.result.map(({ id, text }) => [id, text])),
				);
			};
		});
	});

const text = (id: number, version = "1") =>
	`The text of article ${id}, version ${version}.`;

const isKept = (page: Page, articles: number) =>
	expect
		.poll(async () => (await libraryFacts(page))?.articles, { timeout: 10_000 })
		.toBe(articles);

test("the library keeps the list's articles, then only what changed", async ({
	page,
}) => {
	const rows = [3, 2, 1].map((id) => offlineRow(id));
	await serveStatus(page);
	const asked = await serveLibrary(page, rows);
	await turnOn(page);
	await page.goto("/");
	await isKept(page, 3);
	expect(await keptTexts(page)).toEqual({ 1: text(1), 2: text(2), 3: text(3) });
	expect(asked).toEqual([[3, 2, 1]]);

	// One new, one changed, one gone.
	rows.splice(0, 3, offlineRow(4), offlineRow(3, { version: "2" }));
	rows.push(offlineRow(2));
	rows.push(offlineRow(5));
	await page.reload();
	await isKept(page, 4);
	await expect
		.poll(() => keptTexts(page))
		.toEqual({ 2: text(2), 3: text(3, "2"), 4: text(4), 5: text(5) });
	expect(asked.slice(1)).toEqual([[4, 3, 5]]);
});

test("an upgraded app asks for every article again", async ({ page }) => {
	const rows = [offlineRow(2), offlineRow(1)];
	await serveStatus(page);
	const asked = await serveLibrary(page, rows);
	await turnOn(page);
	await page.goto("/");
	await isKept(page, 2);
	// As an older version kept them.
	await page.evaluate(
		() =>
			new Promise((resolve) => {
				const opening = indexedDB.open("feedora");
				opening.onsuccess = () => {
					const db = opening.result;
					const writing = db.transaction("kept", "readwrite");
					const versions = { 1: "0.9.0 1", 2: "0.9.0 1" };
					writing.objectStore("kept").put(versions, "versions");
					writing.oncomplete = () => {
						db.close();
						resolve(null);
					};
				};
			}),
	);
	await page.reload();
	await expect
		.poll(() => asked)
		.toEqual([
			[2, 1],
			[2, 1],
		]);
});

test("an update cut short goes on where it stopped", async ({ page }) => {
	const rows = Array.from({ length: 120 }, (_, n) => offlineRow(120 - n));
	await serveStatus(page);
	const asked = await serveLibrary(page, rows);
	let answers = 1;
	await page.route("/api/offline/articles?*", (route) =>
		answers-- > 0 ? route.fallback() : route.abort(),
	);
	await turnOn(page);
	await page.goto("/");
	await expect
		.poll(async () => Object.keys(await keptTexts(page)))
		.toHaveLength(50);
	expect((await libraryFacts(page)).articles).toBe(50);

	answers = 10;
	await page.reload();
	await isKept(page, 120);
	// The first 50 aren't asked for again.
	expect(asked.map((ids) => [ids.length, ids[0]])).toEqual([
		[50, 120],
		[50, 70],
		[20, 20],
	]);
});

test("an article deleted meanwhile is left out", async ({ page }) => {
	const rows: OfflineRow[] = [offlineRow(2), offlineRow(1)];
	await serveStatus(page);
	await serveLibrary(page, rows);
	await page.route("/api/offline", (route) =>
		route.fulfill({
			json: { items: [...rows, offlineRow(9)], newest: null },
		}),
	);
	await turnOn(page);
	await page.goto("/");
	await isKept(page, 3);
	expect(await keptTexts(page)).toEqual({ 1: text(1), 2: text(2) });
});

test("nothing is kept while offline reading is off", async ({ page }) => {
	await serveStatus(page);
	const asked = await serveLibrary(page, [offlineRow(1)]);
	await page.goto("/");
	await expect(page.getByRole("heading", { name: "Stream" })).toBeVisible();
	// As long as the library waits for the page to be idle, and more.
	await page.evaluate(
		() =>
			new Promise((resolve) => requestIdleCallback(resolve, { timeout: 5000 })),
	);
	await page.waitForTimeout(300);
	expect(asked).toEqual([]);
	expect(await page.evaluate(() => indexedDB.databases())).toEqual([]);
	expect(
		await page.evaluate(() => navigator.serviceWorker.getRegistrations()),
	).toEqual([]);
});

test("the articles go at sign-out, and when the session has ended", async ({
	page,
}) => {
	await serveStatus(page);
	await serveLibrary(page, [offlineRow(1)]);
	await page.route("/api/account", (route) =>
		route.fulfill({ json: { username: "reader" } }),
	);
	await page.route("/api/auth/logout", (route) =>
		route.fulfill({ status: 204 }),
	);
	await turnOn(page);
	await page.goto("/settings#account");
	await isKept(page, 1);
	await page.getByRole("button", { name: "Sign out", exact: true }).click();
	await expect(page).toHaveURL(/\/login/);
	expect(await libraryFacts(page)).toBe(null);
	expect(await keptTexts(page)).toEqual({});

	await page.goto("/");
	await isKept(page, 1);
	const signedOut = {
		status: 401,
		contentType: "application/problem+json",
		json: { code: "not_signed_in", detail: "Sign in first." },
	};
	await page.route("/api/**", (route) => route.fulfill(signedOut));
	await page.reload();
	await expect(page).toHaveURL(/\/login/);
	await expect.poll(() => libraryFacts(page)).toBe(null);
	await expect.poll(() => keptTexts(page)).toEqual({});
});

test("list pictures and icons are kept, and no longer once out of the list", async ({
	page,
}) => {
	const rows = [
		offlineRow(1, { picture: "/api/items/1/picture?v=1" }),
		offlineRow(2, { picture: "/api/items/2/picture?v=1" }),
	];
	await serveStatus(page);
	await serveLibrary(page, rows);
	// From the page, or from the worker once it is there.
	for (const from of [page, page.context()])
		await from.route(/\/api\/items\/\d+\/picture/, (route) =>
			route.fulfill({ contentType: "image/webp", body: "picture" }),
		);
	await turnOn(page);
	await page.goto("/");
	const kept = () =>
		page.evaluate(async () => {
			const cache = await caches.open("feedora-pictures");
			return (await cache.keys()).map(({ url }) => new URL(url).search);
		});
	await expect.poll(kept).toHaveLength(2);

	rows[1] = offlineRow(2, { picture: "/api/items/2/picture?v=2" });
	rows.shift();
	await page.reload();
	await expect.poll(kept).toEqual(["?v=2"]);

	// A proxy's sign-in page isn't a picture.
	rows[0] = offlineRow(3, { picture: "/api/items/3/picture?v=3" });
	for (const from of [page, page.context()])
		await from.route(/\/api\/items\/3\/picture/, (route) =>
			route.fulfill({ contentType: "text/html", body: "Sign in" }),
		);
	await page.reload();
	await expect.poll(kept).toEqual([]);
});
