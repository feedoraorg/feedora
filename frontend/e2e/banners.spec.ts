// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import { isStatus, serveStatus, status, VERSION } from "./status";

const UNREACHABLE = "Can't reach Feedora, retrying…";

function banner(page: Page) {
	return page.getByRole("status", { name: "Connection and updates" });
}

test("a lost connection shows a banner until Feedora answers again", async ({
	page,
}) => {
	// Time still flows (TanStack Query schedules its updates with timers), but
	// the test jumps over the waits.
	await page.clock.install();
	let up = true;
	let polls = 0;
	await serveStatus(page);
	await page.route(isStatus, (route) => {
		polls++;
		return up
			? route.fulfill({ json: status() })
			: route.abort("connectionrefused");
	});
	await page.goto("/");
	await expect.poll(() => polls).toBe(1);
	await expect(banner(page)).toBeEmpty();
	const main = await page.getByRole("main").boundingBox();

	up = false;
	await page.clock.runFor(60_000);
	await expect(banner(page)).toHaveText(UNREACHABLE);
	expect(polls).toBe(2);
	// Over the content: nothing moved.
	expect(await page.getByRole("main").boundingBox()).toEqual(main);

	// Retries 2 s, then 4 s later.
	// Margins of a second absorb the real time the checks take.
	await page.clock.runFor(1000);
	expect(polls).toBe(2);
	await page.clock.runFor(1000);
	await expect.poll(() => polls).toBe(3);
	await expect(banner(page)).toHaveText(UNREACHABLE);
	up = true;
	await page.clock.runFor(2000);
	expect(polls).toBe(3);
	await page.clock.runFor(2000);
	await expect.poll(() => polls).toBe(4);
	await expect(banner(page)).toBeEmpty();
});

test("a proxy's Bad Gateway while Feedora restarts counts as unreachable", async ({
	page,
}) => {
	await serveStatus(page);
	await page.route(isStatus, (route) =>
		route.fulfill({
			status: 502,
			contentType: "text/html",
			body: "<h1>502</h1>",
		}),
	);
	// The browser logs the 502 itself; the page logs no error of its own.
	const errors: string[] = [];
	page.on("pageerror", (error) => errors.push(error.message));
	await page.goto("/");
	await expect(banner(page)).toHaveText(UNREACHABLE);
	expect(errors).toEqual([]);
});

test("a server update offers a reload and never reloads by itself", async ({
	page,
}) => {
	await serveStatus(page, { version: `${VERSION}-next` });
	let loads = 0;
	page.on("load", () => loads++);
	await page.goto("/");
	const reload = page.getByRole("button", { name: "Reload" });
	await expect(banner(page)).toContainText("New version available");
	await expect(reload).toBeVisible();
	expect(loads).toBe(1);

	await page.unroute(isStatus);
	await serveStatus(page);
	await Promise.all([page.waitForEvent("load"), reload.click()]);
	await expect(banner(page)).toBeEmpty();
});

test("a first status that never answers shows the banner after 30 s, then recovers", async ({
	page,
}) => {
	await page.clock.install();
	await serveStatus(page);
	let isHanging = true;
	let asked = 0;
	await page.route(isStatus, (route) => {
		asked++;
		// Left without an answer, as on a phone that changed network.
		if (!isHanging) return route.fulfill({ json: status() });
	});
	await page.goto("/");
	await expect(
		page.getByRole("heading", { name: "Add your first sources" }),
	).toBeVisible();
	const banner = page.getByText("Can't reach Feedora");
	await page.clock.runFor(20_000);
	await expect(banner).toHaveCount(0);
	// The page took over the request that started before its code.
	expect(asked).toBe(1);
	await page.clock.runFor(10_000);
	await expect(banner).toBeVisible();
	isHanging = false;
	await page.clock.runFor(2_000);
	await expect(banner).toHaveCount(0);
	expect(asked).toBe(2);
});

test("one timer polls the status, whatever the page shows", async ({
	page,
}) => {
	await page.addInitScript(() => {
		const timers = new Set<number>();
		const { setInterval, clearInterval } = window;
		window.setInterval = ((run: () => void, wait?: number) => {
			const id = setInterval(run, wait);
			if (wait === 60_000) timers.add(id);
			return id;
		}) as typeof window.setInterval;
		window.clearInterval = (id) => {
			timers.delete(Number(id));
			clearInterval(id);
		};
		Object.assign(window, { minuteTimers: timers });
	});
	await serveStatus(page);
	await page.goto("/");
	await expect(
		page.getByRole("heading", { name: "Add your first sources" }),
	).toBeVisible();
	await expect
		.poll(() =>
			page.evaluate(
				() =>
					(window as unknown as { minuteTimers: Set<number> }).minuteTimers
						.size,
			),
		)
		.toBe(1);
});
