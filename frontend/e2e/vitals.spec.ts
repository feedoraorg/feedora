import { expect, type Page, type Request, test } from "@playwright/test";
import { serveStatus } from "./status";

/** Hides the page and shows it again, as switching tabs or apps does. The
    browser's own visibilitychange on leaving the page sends its beacon after
    the page's requests can be intercepted, so the event is the page's. */
async function switchAway(page: Page) {
	await page.evaluate(() => {
		for (const state of ["hidden", "visible"]) {
			Object.defineProperty(document, "visibilityState", {
				configurable: true,
				get: () => state,
			});
			document.dispatchEvent(new Event("visibilitychange", { bubbles: true }));
		}
	});
}

test("a page view sends its Core Web Vitals once, when first hidden", async ({
	page,
	baseURL,
}, testInfo) => {
	await serveStatus(page);
	const beacons: Request[] = [];
	await page.route("/api/vitals", (route) => {
		beacons.push(route.request());
		return route.fulfill({ status: 204 });
	});
	// The measuring code loads once the first screen is idle.
	const measuring = page.waitForResponse(/\/assets\/report-[\w-]+\.js$/);
	await page.goto("/");
	await measuring;
	// A click the page takes 100 ms to answer.
	await page.evaluate(() =>
		addEventListener("click", () => {
			const end = performance.now() + 100;
			while (performance.now() < end);
		}),
	);
	const timed = page.evaluate(
		() =>
			new Promise((resolve) =>
				new PerformanceObserver(resolve).observe({
					type: "event",
					durationThreshold: 16,
				}),
			),
	);
	await page.getByRole("heading", { level: 1 }).first().click();
	// The browser reports the interaction after its next frame, and web-vitals
	// takes it in when idle, within a second.
	await timed;
	await page.evaluate(
		() =>
			new Promise((resolve) => requestIdleCallback(resolve, { timeout: 1100 })),
	);
	await switchAway(page);
	await expect.poll(() => beacons.length).toBe(1);
	await page.getByRole("heading", { level: 1 }).first().click();
	await switchAway(page);

	const [beacon] = beacons;
	// Feedora's origin, which the server checks.
	expect(beacon?.headers().origin).toBe(baseURL);
	expect(beacon?.headers()["content-type"]).toBe("application/json");
	const view = beacon?.postDataJSON();
	expect(view).toEqual({
		page: "list",
		device: testInfo.project.name === "phone" ? "phone" : "desktop",
		LCP: expect.any(Number),
		INP: expect.any(Number),
		CLS: expect.any(Number),
	});
	expect(view.INP).toBeGreaterThanOrEqual(100);
	expect(beacons).toHaveLength(1);
});
