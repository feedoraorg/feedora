import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import type { Source } from "../src/lib/apiTypes";
import { serveStatus } from "./status";

// The app targets WCAG 2.2 AA.
const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

const SOURCE: Source = {
	id: 1,
	kind: "rss",
	url: "https://feedora.example.com/feed",
	title: "Le Monde",
	feed_title: "Le Monde",
	custom_title: null,
	text_from: "page",
	status: "active",
	unread: 0,
	error_since: null,
	last_error: null,
	last_new_at: null,
	icon_url: null,
};

const PROBLEM = "application/problem+json";

/** Every API request refused with `code`, as without a session. */
async function refuseAll(page: Page, code: "not_signed_in" | "setup_required") {
	await page.route("/api/**", (route) =>
		route.fulfill({
			status: 401,
			contentType: PROBLEM,
			json: { code, detail: "Sign in." },
		}),
	);
}

/** Answers `path` with 204 and returns the JSON bodies it received. */
async function accept(page: Page, path: string): Promise<unknown[]> {
	const bodies: unknown[] = [];
	await page.route(path, (route) => {
		bodies.push(route.request().postDataJSON());
		return route.fulfill({ status: 204 });
	});
	return bodies;
}

test("a fresh install opens setup, which leads to the first sources", async ({
	page,
}) => {
	await refuseAll(page, "setup_required");
	await page.goto("/starred");
	await expect(page).toHaveURL("/setup");
	await expect(
		page.getByRole("heading", { name: "Set up Feedora" }),
	).toBeVisible();
	await expect(page).toHaveTitle("Set up Feedora · Feedora");

	const rules = page.getByRole("listitem");
	await expect(rules).toHaveText([
		"8 characters or more (not yet)",
		"A lowercase letter (not yet)",
		"An uppercase letter (not yet)",
		"A digit (not yet)",
		"Different from the username (not yet)",
	]);
	await page.getByLabel("Setup code").fill("abcd-efgh-jkmn");
	await page.getByLabel("Username").fill("Reader");
	const password = page.getByLabel("Password");
	await password.fill("feedora");
	await expect(rules.filter({ hasText: "(done)" })).toHaveText([
		"A lowercase letter (done)",
		"Different from the username (done)",
	]);

	// Sent only once the rules are met. Routes added later win, so the
	// signed-in answers come first.
	await serveStatus(page);
	const sent = await accept(page, "/api/auth/setup");
	await page.getByRole("button", { name: "Create the account" }).click();
	await expect(password).toHaveAttribute("aria-invalid", "true");
	await expect(page.getByText("doesn't follow the rules yet")).toBeVisible();

	await password.fill("Feedora1");
	await expect(rules.filter({ hasText: "(not yet)" })).toHaveCount(0);
	await page.getByRole("button", { name: "Create the account" }).click();
	await expect(page).toHaveURL("/");
	await expect(
		page.getByRole("heading", { name: "Add your first sources" }),
	).toBeVisible();
	expect(sent).toEqual([
		{ code: "abcd-efgh-jkmn", username: "Reader", password: "Feedora1" },
	]);
});

test("a wrong setup code is shown", async ({ page }) => {
	await page.goto("/setup");
	await page.route("/api/auth/setup", (route) =>
		route.fulfill({
			status: 403,
			contentType: PROBLEM,
			json: { code: "setup_code_wrong", detail: "Wrong." },
		}),
	);
	await page.getByLabel("Setup code").fill("nope");
	await page.getByLabel("Username").fill("Reader");
	await page.getByLabel("Password").fill("Feedora1");
	await page.getByRole("button", { name: "Create the account" }).click();
	await expect(page.getByRole("alert")).toHaveText(
		"This setup code is wrong. The current one is in Feedora's log.",
	);
	await expect(page).toHaveURL("/setup");
});

test("signing in returns to the page that needed it", async ({ page }) => {
	await refuseAll(page, "not_signed_in");
	await page.goto("/source/1");
	await expect(page).toHaveURL("/login?next=%2Fsource%2F1");
	await expect(page).toHaveTitle("Sign in · Feedora");

	const username = page.getByLabel("Username");
	await expect(username).toBeFocused();
	await expect(username).toHaveAttribute("autocomplete", "username");
	const password = page.getByLabel("Password");
	await expect(password).toHaveAttribute("autocomplete", "current-password");
	await expect(password).toHaveAttribute("type", "password");

	await serveStatus(page, {}, [SOURCE]);
	const sent = await accept(page, "/api/auth/login");
	await username.fill("Reader");
	await password.fill("Feedora1");
	await password.press("Enter");
	await expect(page).toHaveURL("/source/1");
	await expect(page.getByRole("heading", { name: "Le Monde" })).toBeVisible();
	expect(sent).toEqual([{ username: "Reader", password: "Feedora1" }]);
	// Sign-in was replaced: Back doesn't return to it.
	await page.goBack();
	await expect(page).not.toHaveURL(/\/login/);
});

test("a wrong password, then too many attempts, are shown", async ({
	page,
}) => {
	await page.goto("/login");
	let attempts = 0;
	await page.route("/api/auth/login", (route) => {
		attempts++;
		return attempts === 1
			? route.fulfill({
					status: 401,
					contentType: PROBLEM,
					json: { code: "login_failed", detail: "Wrong." },
				})
			: route.fulfill({
					status: 429,
					contentType: PROBLEM,
					headers: { "Retry-After": "2" },
					json: { code: "login_throttled", detail: "Wait." },
				});
	});
	await page.getByLabel("Username").fill("Reader");
	await page.getByLabel("Password").fill("wrong");
	const submit = page.getByRole("button", { name: "Sign in" });
	await submit.click();
	await expect(page.getByRole("alert")).toHaveText(
		"The username or the password is wrong.",
	);

	await submit.click();
	await expect(page.getByRole("alert")).toHaveText(
		"Too many failed attempts. Try again in 2 seconds.",
	);
	await expect(submit).toBeDisabled();
	// Allowed again once the wait is over.
	await expect(submit).toBeEnabled({ timeout: 4000 });
	await expect(page.getByRole("alert")).toHaveCount(0);
	expect(attempts).toBe(2);
});

test("sign-in on a fresh install opens setup", async ({ page }) => {
	await page.goto("/login");
	await page.route("/api/auth/login", (route) =>
		route.fulfill({
			status: 401,
			contentType: PROBLEM,
			json: { code: "setup_required", detail: "Create the account." },
		}),
	);
	await page.getByLabel("Username").fill("Reader");
	await page.getByLabel("Password").fill("Feedora1");
	await page.getByRole("button", { name: "Sign in" }).click();
	await expect(page).toHaveURL("/setup");
	await expect(page.getByLabel("Setup code")).toBeFocused();
});

for (const colorScheme of ["light", "dark"] as const) {
	for (const path of ["/login", "/setup"]) {
		test(`${path} has no accessibility violations (${colorScheme})`, async ({
			page,
		}) => {
			await page.emulateMedia({ colorScheme });
			const errors: string[] = [];
			page.on("console", (message) => {
				if (message.type() === "error") errors.push(message.text());
			});
			await page.goto(path);
			await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
			await page.evaluate(() => document.fonts.ready);
			const results = await new AxeBuilder({ page })
				.withTags(WCAG_TAGS)
				.analyze();
			expect(results.violations).toEqual([]);
			// Neither page makes a request that needs a session.
			expect(errors).toEqual([]);
		});
	}
}
