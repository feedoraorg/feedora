// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "@playwright/test";

// What Chromium needs before it offers "Install app": a manifest that parses
// with no errors, a name, a standalone display, a start URL in scope and icons
// that load. Page.getInstallabilityErrors no longer reports anything, so the
// test reads the manifest as Chromium resolved it and loads its icons.
test("Chromium can install the app", async ({ page, baseURL }) => {
	await page.goto("/");
	const cdp = await page.context().newCDPSession(page);
	const { url, errors, manifest } = await cdp.send("Page.getAppManifest");

	expect(url).toBe(`${baseURL}/manifest.webmanifest`);
	expect(errors).toEqual([]);
	expect(manifest).toMatchObject({
		name: "Feedora",
		display: "kStandalone",
		startUrl: `${baseURL}/`,
		scope: `${baseURL}/`,
	});
	// Android lists the installed app in the share sheet, for saving pages.
	// The errors above cover its params, which CDP reports garbled.
	expect(manifest?.shareTarget).toMatchObject({
		action: `${baseURL}/save`,
		method: "kGet",
	});
	expect(manifest?.icons).toHaveLength(3);
	for (const icon of manifest?.icons ?? []) {
		const reply = await page.request.get(icon.url);
		expect(reply.status()).toBe(200);
		expect(reply.headers()["content-type"]).toBe("image/png");
	}
});
