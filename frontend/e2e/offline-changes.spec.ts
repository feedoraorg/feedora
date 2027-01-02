// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import type {
	ItemState,
	OfflineChange,
	OfflineChanges,
} from "../src/lib/apiTypes";
import {
	goAway,
	keep,
	libraryFacts,
	mark,
	rowLink,
	said,
	showSidebar,
	someRows,
	waiting,
} from "./library";

// The changes made without Feedora (features/offline/changes.ts): kept on the
// device, sent once it answers, each once.

type Server = {
	/** Every request's changes. */
	asked: OfflineChange[][];
	/** Each change once, in order. */
	applied: OfflineChange[];
	/** How the next requests are answered, then as usual. */
	next: ("lost" | "silent" | "signed out" | "unread")[];
	gone: number[];
	refused: number[];
};

/** Applies changes as the server does. */
async function serveChanges(page: Page): Promise<Server> {
	const server: Server = {
		asked: [],
		applied: [],
		next: [],
		gone: [],
		refused: [],
	};
	await page.route("/api/offline/changes", (route) => {
		const { changes } = route.request().postDataJSON() as OfflineChanges;
		server.asked.push(changes);
		const how = server.next.shift();
		if (how === "unread") return route.abort();
		if (how === "signed out")
			return route.fulfill({
				status: 401,
				contentType: "application/problem+json",
				json: { code: "not_signed_in", detail: "Sign in first." },
			});
		if (changes.some(({ item_id }) => server.refused.includes(item_id)))
			return route.fulfill({
				status: 422,
				contentType: "application/problem+json",
				json: { code: "validation_error", detail: "No." },
			});
		const states = changes.map((change): ItemState | null => {
			if (server.gone.includes(change.item_id)) return null;
			if (!server.applied.some(({ id }) => id === change.id))
				server.applied.push(change);
			const state = { read: false, starred: false, picked: false };
			for (const { item_id, state: made } of server.applied)
				if (item_id === change.item_id) Object.assign(state, made);
			return { feedback: null, ...state };
		});
		if (how === "lost") return route.abort();
		if (how === "silent") return;
		return route.fulfill({ json: { states } });
	});
	return server;
}

const made = ({ item_id, state }: OfflineChange) => [item_id, state];
const online = (page: Page) =>
	page.evaluate(() => window.dispatchEvent(new Event("online")));
const starred = (page: Page) =>
	page.getByRole("button", { name: "Star", exact: true });
const toast = (page: Page) =>
	page.getByRole("region", { name: "Notifications" });

test("changes made offline show after a reload, and are sent in order", async ({
	page,
}) => {
	await keep(page, someRows(3));
	const server = await serveChanges(page);
	const comeBack = await goAway(page);
	await page.reload();
	await rowLink(page, 2).click();
	await starred(page).click();
	await expect(page).toHaveTitle(/Article 2/);
	await page.keyboard.press("m");
	await page.keyboard.press("m");
	await expect.poll(() => waiting(page)).toBe(4);
	await page.goto("/");
	await expect(page).toHaveTitle(/^\(2\)/);
	await showSidebar(page);
	await mark(page).click();
	await expect(page.getByText("4 changes to send")).toBeVisible();

	await comeBack();
	await online(page);
	await expect(said(page)).toBeEmpty();
	await expect
		.poll(() => server.applied.map(made))
		.toEqual([
			[2, { read: true, read_via: "open" }],
			[2, { starred: true }],
			[2, { read: false }],
			[2, { read: true }],
		]);
	const [first] = server.applied;
	expect(first?.first_seen_at).toBe("2026-11-03T09:45:00Z");
	expect(first?.seconds_ago).toBeLessThan(60);
	expect(server.asked).toHaveLength(1);
});

test("a change whose answer is lost is sent again, and made once", async ({
	page,
}) => {
	await keep(page, someRows(2));
	const server = await serveChanges(page);
	server.next = ["lost"];
	await rowLink(page, 2).click();
	await expect.poll(() => server.asked.length).toBeGreaterThan(1);
	const [first, second] = server.asked;
	expect(second?.[0]?.id).toBe(first?.[0]?.id);
	expect(server.applied.map(made)).toEqual([
		[2, { read: true, read_via: "open" }],
	]);
	await expect(toast(page)).toHaveCount(0);
});

test("a change the page closed on is sent by the next one", async ({
	page,
}) => {
	await keep(page, someRows(2));
	const server = await serveChanges(page);
	server.next = ["silent"];
	await rowLink(page, 2).click();
	await starred(page).click();
	await expect.poll(() => server.asked.length).toBe(1);
	await expect.poll(() => waiting(page)).toBe(2);
	await page.goto("/");
	await expect.poll(() => server.applied.length).toBe(2);
	expect(server.applied.map(made)).toEqual([
		[2, { read: true, read_via: "open" }],
		[2, { starred: true }],
	]);
});

test("Mark all as read marks the kept articles, and Undo takes it back", async ({
	page,
}) => {
	const rows = someRows(3);
	if (rows[0]) rows[0].read = true;
	await keep(page, rows);
	const server = await serveChanges(page);
	const comeBack = await goAway(page);
	await page.reload();
	await expect(rowLink(page, 2)).toBeVisible();
	await page.keyboard.press("Shift+A");
	const question = page.getByRole("alertdialog");
	await expect(question).toContainText("2 unread articles in Stream");
	await question.getByRole("button", { name: "Mark as read" }).click();
	await expect(page).toHaveTitle(/^Stream/);
	await expect(toast(page)).toContainText("Marked 2 articles as read");
	await toast(page).getByRole("button", { name: "Undo" }).click();
	await expect(page).toHaveTitle(/^\(2\)/);
	await comeBack();
	await online(page);
	await expect
		.poll(() => server.applied.map(made))
		.toEqual([
			[2, { read: true, read_via: "bulk" }],
			[1, { read: true, read_via: "bulk" }],
			[2, { read: false }],
			[1, { read: false }],
		]);
});

test("only what is gone or refused is lost, and that is said", async ({
	page,
}) => {
	await keep(page, someRows(5));
	const server = await serveChanges(page);
	server.gone = [4];
	server.refused = [2];
	const comeBack = await goAway(page);
	await page.reload();
	await rowLink(page, 5).click();
	await expect(page).toHaveTitle(/Article 5/);
	for (const id of [4, 3, 2, 1]) {
		await page.keyboard.press("j");
		await expect(page).toHaveTitle(new RegExp(`Article ${id}`));
	}
	await comeBack();
	await online(page);
	await expect(toast(page)).toContainText("its article is gone");
	await expect
		.poll(() => server.applied.map(({ item_id }) => item_id))
		.toEqual([5, 3, 1]);
	await expect.poll(() => waiting(page)).toBe(0);
});

test("signing out deletes the articles, and loses no change", async ({
	page,
}) => {
	await keep(page, someRows(2));
	const server = await serveChanges(page);
	await page.route("/api/account", (route) =>
		route.fulfill({ json: { username: "ada", sessions: [] } }),
	);
	await page.route("/api/auth/logout", (route) =>
		route.fulfill({ status: 204 }),
	);
	server.next = Array(20).fill("unread");
	await rowLink(page, 2).click();
	await expect.poll(() => waiting(page)).toBe(1);
	await page.goto("/settings#account");
	await page.getByRole("button", { name: "Sign out", exact: true }).click();
	await expect(page).toHaveURL(/\/login/);
	expect(await libraryFacts(page)).toBe(null);
	expect(await waiting(page)).toBe(1);
	// Signed in again.
	server.next = [];
	await page.goto("/");
	await expect
		.poll(() => server.applied.map(made))
		.toEqual([[2, { read: true, read_via: "open" }]]);
});

test("a session that ended deletes the articles, not the changes", async ({
	page,
}) => {
	await keep(page, someRows(2));
	const server = await serveChanges(page);
	server.next = ["signed out"];
	await rowLink(page, 2).click();
	await expect(page).toHaveURL(/\/login/);
	await expect.poll(() => libraryFacts(page)).toBe(null);
	expect(server.applied).toEqual([]);
	// Signed in again.
	await page.goto("/");
	await expect
		.poll(() => server.applied.map(made))
		.toEqual([[2, { read: true, read_via: "open" }]]);
});
