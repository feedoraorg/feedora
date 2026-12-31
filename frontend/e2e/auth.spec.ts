// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import type { Source } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { serveStatus } from "./status";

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
	fetched: true,
	icon_url: null,
	rules: null,
	text_choice: true,
	category_id: null,
	in_stream: true,
	auto_summaries: false,
	turned_off: false,
	login_refused: false,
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
		"15 to 256 characters (not yet)",
		"Different from the username (not yet)",
	]);
	await page.getByLabel("Setup code").fill("abcd-efgh-jkmn");
	await page.getByLabel("Username").fill("Reader");
	const password = page.getByLabel("Password");
	await password.fill("feedora");
	await expect(rules.filter({ hasText: "(done)" })).toHaveText([
		"Different from the username (done)",
	]);

	// Sent only once the rules are met. Routes added later win, so the
	// signed-in answers come first.
	await serveStatus(page);
	const sent = await accept(page, "/api/auth/setup");
	await page.getByRole("button", { name: "Create the account" }).click();
	await expect(password).toHaveAttribute("aria-invalid", "true");
	await expect(password).toBeFocused();
	await expect(page.getByText("doesn't follow the rules yet")).toBeVisible();

	await password.fill("feedora at home");
	await expect(rules.filter({ hasText: "(not yet)" })).toHaveCount(0);
	await page.getByRole("button", { name: "Create the account" }).click();
	await expect(page).toHaveURL("/");
	await expect(
		page.getByRole("heading", { name: "Add your first sources" }),
	).toBeVisible();
	// With the browser's time zone, for schedules and dates.
	const timeZone = await page.evaluate(
		() => Intl.DateTimeFormat().resolvedOptions().timeZone,
	);
	expect(sent).toEqual([
		{
			code: "abcd-efgh-jkmn",
			username: "Reader",
			password: "feedora at home",
			time_zone: timeZone,
		},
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
	await page.getByLabel("Password").fill("feedora at home");
	await page.getByRole("button", { name: "Create the account" }).click();
	// On its field, which takes the focus.
	const code = page.getByLabel("Setup code");
	await expect(code).toBeFocused();
	await expect(code).toHaveAccessibleDescription(
		/This setup code is wrong\. The current one is in Feedora's log\./,
	);
	await expect(page).toHaveURL("/setup");
	await code.fill("other");
	await expect(code).not.toHaveAttribute("aria-invalid", "true");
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
	await password.fill("feedora at home");
	await password.press("Enter");
	await expect(page).toHaveURL("/source/1");
	await expect(page.getByRole("heading", { name: "Le Monde" })).toBeVisible();
	expect(sent).toEqual([{ username: "Reader", password: "feedora at home" }]);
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
	await expect(
		page.getByRole("link", { name: "Forgotten password?" }),
	).toHaveAttribute("href", "https://feedora.org/docs/forgotten-password/");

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
	await page.getByLabel("Password").fill("feedora at home");
	await page.getByRole("button", { name: "Sign in" }).click();
	await expect(page).toHaveURL("/setup");
	await expect(page.getByLabel("Setup code")).toBeFocused();
});

for (const path of ["/login", "/setup"]) {
	test(`${path} has no accessibility violations`, async ({ page }) => {
		const errors: string[] = [];
		page.on("console", (message) => {
			if (message.type() === "error") errors.push(message.text());
		});
		await page.goto(path);
		await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
		await expectAccessibleInBothSchemes(page);
		// Neither page makes a request that needs a session.
		expect(errors).toEqual([]);
	});
}

for (const path of ["/login", "/setup"]) {
	test(`${path} over plain HTTP says how to open Feedora instead`, async ({
		page,
		baseURL,
	}) => {
		// A server's address: the browser keeps no Secure cookie there.
		await page.route("http://feedora.example.com:7755/**", async (route) => {
			const { pathname } = new URL(route.request().url());
			await route.fulfill({
				response: await route.fetch({ url: baseURL + pathname }),
			});
		});
		await page.goto(`http://feedora.example.com:7755${path}`);
		await expect(page.getByText("Open Feedora over HTTPS")).toBeVisible();
		await expect(page.getByText("http://localhost:7755")).toBeVisible();
		await expect(
			page.getByRole("link", { name: "How to set up HTTPS" }),
		).toHaveAttribute("href", "https://feedora.org/docs/reverse-proxy/");
		await expect(page.getByRole("textbox")).toHaveCount(0);
		await expectAccessibleInBothSchemes(page);
		await page.screenshot({ path: test.info().outputPath("http.png") });
	});
}

test("where plain HTTP is allowed, sign-in shows its form", async ({
	page,
	baseURL,
}) => {
	await page.route("http://feedora.example.com:7755/**", async (route) => {
		const { pathname } = new URL(route.request().url());
		const response = await route.fetch({ url: baseURL + pathname });
		if (pathname !== "/login") return route.fulfill({ response });
		// What the server adds with FEEDORA_ALLOW_HTTP.
		const body = (await response.text()).replace(
			"</head>",
			'<meta name="feedora-allow-http"></head>',
		);
		await route.fulfill({ response, body });
	});
	await page.goto("http://feedora.example.com:7755/login");
	await expect(page.getByLabel("Username")).toBeVisible();
	await expect(page.getByText("Open Feedora over HTTPS")).toHaveCount(0);
	// A font may still be on its way.
	await page.unrouteAll({ behavior: "ignoreErrors" });
});

test("trying the session cookie leaves nothing behind", async ({
	page,
	context,
}) => {
	await page.goto("/login");
	await expect(page.getByLabel("Username")).toBeVisible();
	expect(await context.cookies()).toEqual([]);
});
