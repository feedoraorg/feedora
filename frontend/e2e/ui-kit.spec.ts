import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

// The ui/ components on the test page built from e2e/ui-kit, served by the
// backend with the app's headers. Each state opens one overlay, since axe only
// checks what is in the page.
const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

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

for (const colorScheme of ["light", "dark"] as const) {
	for (const [state, open] of Object.entries(states)) {
		test(`the UI kit has no accessibility violations (${colorScheme}, ${state})`, async ({
			page,
		}) => {
			await page.emulateMedia({ colorScheme });
			// Console errors include what the CSP blocks.
			const errors: string[] = [];
			page.on("pageerror", (error) => errors.push(error.message));
			page.on("console", (message) => {
				if (message.type() === "error") errors.push(message.text());
			});

			await page.goto("/ui-kit.html");
			await expect(page.getByRole("heading", { name: "UI kit" })).toBeVisible();
			await page.evaluate(() => document.fonts.ready);
			await open(page);
			// An overlay still animating in blends its colors with the page.
			await page.evaluate(() =>
				Promise.all(
					document.getAnimations().map((animation) => animation.finished),
				),
			);

			const results = await new AxeBuilder({ page })
				.withTags(WCAG_TAGS)
				.analyze();
			expect(results.violations).toEqual([]);
			expect(errors).toEqual([]);
		});
	}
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

test("a select changes its value from the keyboard", async ({ page }) => {
	await page.goto("/ui-kit.html");
	const select = page.getByRole("button", { name: /Check for new articles/ });
	await select.focus();
	await page.keyboard.press("Enter");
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
