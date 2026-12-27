// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, type Route } from "@playwright/test";

const API = "/api/**";
const unreachable = (route: Route) => route.abort("internetdisconnected");

/** Takes the device's network away: the browser says it's offline, and no
    request reaches Feedora. */
export async function goOffline(page: Page) {
	await page.route(API, unreachable);
	await page.context().setOffline(true);
}

/** Brings the network back, and waits until Feedora has answered again. */
export async function goOnline(page: Page) {
	await page.unroute(API, unreachable);
	await page.context().setOffline(false);
	await expect(page.getByText("Can't reach Feedora")).toBeHidden();
}
