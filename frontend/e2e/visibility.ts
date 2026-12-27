// SPDX-License-Identifier: AGPL-3.0-only

import type { Page } from "@playwright/test";

/** Hides the page and shows it again, as switching tabs or apps does.
    Headless Chromium never hides a page, and the browser's own
    visibilitychange on leaving the page sends its beacon after the page's
    requests can be intercepted, so the event is the page's. */
export async function switchAway(page: Page) {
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
