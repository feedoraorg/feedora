// SPDX-License-Identifier: AGPL-3.0-only

import type { Page } from "@playwright/test";

/** Presses one of the list header's actions, Mark all as read or the view's
    own (Source details, Edit search, Edit topic), in its ⋯ menu. */
export async function listAction(page: Page, name: string) {
	const pane = page.getByRole("region", { name: "Articles" });
	await pane.getByRole("button", { name: "List actions" }).click();
	await page.getByRole("menuitem", { name, exact: true }).click();
}
