// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import {
	goAway,
	keep,
	libraryFacts,
	offlineRow,
	rowLink,
	SOURCE,
	serveLibrary,
	someRows,
	waiting,
} from "./library";
import { serveStatus } from "./status";

// The switch of offline reading (Settings › Data) and its default.

const theSwitch = (page: Page) =>
	page.getByRole("switch", { name: "Read offline on this device" });
/** What the browser keeps for it: databases with articles, files, worker. */
const kept = (page: Page) =>
	page.evaluate(async () => ({
		caches: (await caches.keys()).length,
		workers: (await navigator.serviceWorker.getRegistrations()).length,
		facts: localStorage.getItem("feedora.library"),
	}));

test("off in a browser tab, turned on and off in Settings", async ({
	page,
}) => {
	await serveStatus(page, {}, [SOURCE]);
	await serveLibrary(page, [offlineRow(2), offlineRow(1)]);
	await page.goto("/settings#offline");
	await expect(theSwitch(page)).not.toBeChecked();
	expect(await kept(page)).toEqual({ caches: 0, workers: 0, facts: null });

	await theSwitch(page).click({ force: true });
	await expect(theSwitch(page)).toBeChecked();
	await expect(
		page.getByText(/2 articles on this device · .+ · Updated now/),
	).toBeVisible();
	await expect.poll(async () => (await kept(page)).caches).toBe(2);

	await theSwitch(page).click({ force: true });
	await expect(theSwitch(page)).not.toBeChecked();
	await expect
		.poll(() => kept(page))
		.toEqual({ caches: 0, workers: 0, facts: null });
});

test("Update now asks for what is new, and says when it can't", async ({
	page,
}) => {
	const rows = someRows(2);
	await keep(page, rows);
	await page.goto("/settings#offline");
	rows.unshift(offlineRow(9));
	const update = page.getByRole("button", { name: "Update now" });
	await update.click();
	await expect(page.getByText(/3 articles on this device/)).toBeVisible();
	await goAway(page);
	await update.click();
	await expect(
		page.getByRole("region", { name: "Notifications" }),
	).toContainText("Feedora can't be reached");
});

test("turning it off asks first when changes wait", async ({ page }) => {
	await keep(page, someRows(2));
	await goAway(page);
	await rowLink(page, 2).click();
	await expect.poll(() => waiting(page)).toBe(1);
	await page.goto("/settings#offline");
	await theSwitch(page).click({ force: true });
	const question = page.getByRole("alertdialog");
	await expect(question).toContainText("1 change made offline");
	await question.getByRole("button", { name: "Cancel" }).click();
	await expect(theSwitch(page)).toBeChecked();
	expect((await libraryFacts(page)).articles).toBe(2);

	await theSwitch(page).click({ force: true });
	await question.getByRole("button", { name: "Turn off" }).click();
	await expect(theSwitch(page)).not.toBeChecked();
	await expect.poll(() => libraryFacts(page)).toBe(null);
});

test("on by default in the installed app", async ({ page }) => {
	await serveStatus(page, {}, [SOURCE]);
	await serveLibrary(page, [offlineRow(1)]);
	await page.addInitScript(() => {
		const matches = window.matchMedia.bind(window);
		window.matchMedia = (query) =>
			query === "(display-mode: standalone)"
				? Object.assign(matches("all"), {})
				: matches(query);
	});
	await page.goto("/settings#offline");
	await expect(theSwitch(page)).toBeChecked();
	await expect.poll(async () => (await libraryFacts(page))?.articles).toBe(1);
	// The choice made there stays.
	await theSwitch(page).click({ force: true });
	await expect.poll(() => libraryFacts(page)).toBe(null);
	await page.reload();
	await expect(theSwitch(page)).not.toBeChecked();
});

test("without HTTPS the switch says why it is off", async ({ page }) => {
	await serveStatus(page);
	await page.addInitScript(() =>
		Object.defineProperty(window, "isSecureContext", { value: false }),
	);
	await page.goto("/settings#offline");
	await expect(theSwitch(page)).toBeDisabled();
	await expect(page.getByText("Not available here")).toBeVisible();
});
