import type { Page } from "@playwright/test";

/** Presses one of the list header's actions, Mark all as read or the view's
    own (Source details, Edit search, Edit topic): its button on a wide
    header, else its item in the header's ⋯ menu. */
export async function listAction(page: Page, name: string) {
	const pane = page.getByRole("region", { name: "Articles" });
	const button = pane.getByRole("button", { name, exact: true });
	if (await button.isVisible()) return button.click();
	await pane.getByRole("button", { name: "List actions" }).click();
	await page.getByRole("menuitem", { name, exact: true }).click();
}
