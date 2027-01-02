// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import { expectAccessibleInBothSchemes } from "./axe";

// The ui/ components on the test page built from e2e/ui-kit, served by the
// backend with the app's headers. Each state opens one overlay, since axe only
// checks what is in the page.

const states: Record<string, (page: Page) => Promise<void>> = {
	closed: async () => {},
	tooltip: async (page) => {
		// Keyboard focus shows the tooltip at once; the icon button comes first.
		await page.keyboard.press("Tab");
		await expect(page.getByRole("tooltip")).toHaveText("More actions");
	},
	menu: async (page) => {
		await page.getByRole("button", { name: "More actions" }).click();
		await expect(page.getByRole("menu")).toBeVisible();
	},
	popover: async (page) => {
		await page.getByRole("button", { name: "Details" }).click();
		await expect(page.getByRole("dialog", { name: "Details" })).toBeVisible();
	},
	dialog: async (page) => {
		await page.getByRole("button", { name: "Delete source" }).click();
		await expect(
			page.getByRole("alertdialog", { name: "Delete this source?" }),
		).toBeVisible();
	},
	toast: async (page) => {
		await page.getByRole("button", { name: "Mark all as read" }).click();
		await expect(page.getByRole("alertdialog")).toContainText(
			"Marked 12 articles as read",
		);
	},
	drawer: async (page) => {
		await page.getByRole("button", { name: "Show sidebar" }).click();
		await expect(
			page.getByRole("dialog", { name: "Sources and views" }),
		).toBeVisible();
	},
	select: async (page) => {
		await page.getByRole("button", { name: /Check for new articles/ }).click();
		await expect(page.getByRole("listbox")).toBeVisible();
	},
};

for (const [state, open] of Object.entries(states)) {
	test(`the UI kit has no accessibility violations (${state})`, async ({
		page,
	}) => {
		// Console errors include what the CSP blocks.
		const errors: string[] = [];
		page.on("pageerror", (error) => errors.push(error.message));
		page.on("console", (message) => {
			if (message.type() === "error") errors.push(message.text());
		});

		await page.goto("/ui-kit.html");
		await expect(page.getByRole("heading", { name: "UI kit" })).toBeVisible();
		await open(page);

		await expectAccessibleInBothSchemes(page);
		// A toast closes by itself after 6 s: it was there for both checks.
		if (state === "toast")
			await expect(page.getByRole("alertdialog")).toBeVisible();
		expect(errors).toEqual([]);
	});
}

test("a dialog keeps focus inside and returns it to its trigger", async ({
	page,
}) => {
	await page.goto("/ui-kit.html");
	const trigger = page.getByRole("button", { name: "Delete source" });
	await trigger.click();
	const dialog = page.getByRole("alertdialog");
	await expect(dialog).toBeFocused();
	for (const name of ["Cancel", "Delete", "Cancel"]) {
		await page.keyboard.press("Tab");
		await expect(dialog.getByRole("button", { name })).toBeFocused();
	}
	await page.keyboard.press("Escape");
	await expect(dialog).toBeHidden();
	await expect(trigger).toBeFocused();
});

// iOS Safari zooms the page into a focused field whose text is under 16 px,
// and Safari draws a search box its own way unless told not to.
test("text fields are 16 px on a touch screen and never the browser's own look", async ({
	page,
	isMobile,
}) => {
	await page.goto("/ui-kit.html");
	const search = page.getByRole("searchbox", { name: "Search articles" });
	for (const field of [
		search,
		page.getByRole("textbox", { name: "Username" }),
	]) {
		await expect(field).toHaveCSS("font-size", isMobile ? "16px" : "13px");
	}
	await expect(search).toHaveCSS("appearance", "none");
});

// The browser's own clear button is hidden, so the box's × is the only one.
test("the search box's clear button shows with text and keeps the focus", async ({
	page,
}) => {
	await page.goto("/ui-kit.html");
	const search = page.getByRole("searchbox", { name: "Search articles" });
	const clear = page.getByRole("button", { name: "Clear search" });
	await expect(clear).toHaveCount(0);

	await search.fill("linux desktop");
	await expect(clear).toBeVisible();
	// The words stop before the button.
	const [box, button] = await Promise.all([
		search.boundingBox(),
		clear.boundingBox(),
	]);
	const padding = await search.evaluate((input) =>
		Number.parseFloat(getComputedStyle(input).paddingInlineEnd),
	);
	expect(box && button).toBeTruthy();
	if (box && button) {
		expect(box.x + box.width - padding).toBeLessThanOrEqual(button.x);
		expect(button.y).toBeGreaterThanOrEqual(box.y);
		expect(button.y + button.height).toBeLessThanOrEqual(box.y + box.height);
	}

	await clear.click();
	await expect(search).toHaveValue("");
	await expect(search).toBeFocused();
	await expect(clear).toHaveCount(0);

	// From the keyboard, Escape clears: Tab goes past the button.
	await search.fill("rust");
	await search.press("Tab");
	await expect(clear).not.toBeFocused();
	await search.focus();
	await search.press("Escape");
	await expect(search).toHaveValue("");
	await expect(clear).toHaveCount(0);
});

test("a select changes its value from the keyboard", async ({ page }) => {
	await page.goto("/ui-kit.html");
	const select = page.getByRole("button", { name: /Check for new articles/ });
	await select.focus();
	await page.keyboard.press("Enter");
	// It renders as a transition, so it may appear a moment after the key.
	await expect(page.getByRole("listbox")).toBeVisible();
	await page.keyboard.press("ArrowDown");
	await page.keyboard.press("Enter");
	await expect(page.getByRole("listbox")).toBeHidden();
	await expect(select).toHaveText("Every hour");
	// The chevron only: the option's check mark stays in the list.
	await expect(select.locator("svg")).toHaveCount(1);
});

test("a toast's Undo reverts its action, also with z", async ({ page }) => {
	await page.goto("/ui-kit.html");
	const markAll = page.getByRole("button", { name: "Mark all as read" });
	const toast = page.getByRole("alertdialog");

	await markAll.click();
	await expect(page.getByText("0 unread")).toBeVisible();
	await toast.getByRole("button", { name: "Undo" }).click();
	await expect(page.getByText("12 unread")).toBeVisible();
	await expect(toast).toBeHidden();

	await markAll.click();
	await page.keyboard.press("z");
	await expect(page.getByText("12 unread")).toBeVisible();
	await expect(toast).toBeHidden();
	// Without a toast, z does nothing.
	await page.keyboard.press("z");
	await expect(page.getByText("12 unread")).toBeVisible();
});

test("one toast shows at a time, for 6 s", async ({ page }) => {
	await page.clock.install();
	await page.goto("/ui-kit.html");
	const toast = page.getByRole("alertdialog");
	// From here time only passes with `runFor`, however slow the machine is.
	await page.clock.pauseAt(await page.evaluate(() => Date.now() + 1000));
	await page.getByRole("button", { name: "Mark all as read" }).click();
	await page.getByRole("button", { name: "Copy link" }).click();
	await expect(toast).toHaveCount(1);
	await expect(toast).toContainText("Link copied");
	// The pointer stays off the toast, which would pause its timer.
	await page.mouse.move(0, 0);
	await page.clock.runFor(5900);
	await expect(toast).toBeVisible();
	await page.clock.runFor(200);
	await expect(toast).toBeHidden();
});
