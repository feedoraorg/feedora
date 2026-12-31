// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import type { NewRule, Rule, RuleChange, Source } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { goOffline, goOnline } from "./offline";
import { DEFAULT_RULE, serveStatus } from "./status";

function source(id: number, title: string, kind: Source["kind"]): Source {
	return {
		id,
		kind,
		url: `https://feedora.example.com/${id}/feed`,
		title,
		feed_title: title,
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
		text_choice: kind === "rss" || kind === "hn",
		category_id: null,
		in_stream: true,
		auto_summaries: false,
		turned_off: false,
		login_refused: false,
	};
}

const SOURCES = [
	source(2, "Le Monde", "rss"),
	source(3, "Korben", "rss"),
	source(4, "Hacker News: Front page", "hn"),
];

const TITLES: Rule = {
	id: 2,
	kind: "title_pattern",
	params: { terms: ["#sponso"] },
	scope: { kinds: [], sources: [3] },
	enabled: true,
	hidden: 4,
};

const DOMAINS: Rule = {
	id: 3,
	kind: "domain",
	params: { domains: ["youtube.com"] },
	scope: { kinds: ["hn"], sources: [] },
	enabled: false,
	hidden: 0,
};

type Request = { method: string; url: URL; body: unknown };

/** Serves the rules and answers their changes as the backend does, a term
    "/[a-/" refused as it refuses it, or every change with `failing`, each
    after `delay` ms; records the requests. */
async function serveRules(
	page: Page,
	initial: Rule[],
	{ failing = false, delay = 0 } = {},
) {
	let rules = initial;
	const requests: Request[] = [];
	await serveStatus(page, { time_zone: "Europe/Paris" }, SOURCES);
	await page.route(
		(url) =>
			url.pathname.startsWith("/api/filters") &&
			!url.pathname.endsWith("/hidden"),
		async (route) => {
			const request = route.request();
			const url = new URL(request.url());
			const method = request.method();
			if (method === "GET") return route.fulfill({ json: rules });
			const body = request.postDataJSON();
			requests.push({ method, url, body });
			const id = Number(url.pathname.split("/").at(-1));
			if (method === "POST") {
				const added = body as NewRule;
				const rule: Rule = {
					id: 10,
					kind: added.kind,
					params: added.params,
					scope: added.scope ?? { kinds: [], sources: [] },
					enabled: added.enabled ?? true,
					hidden: 0,
				};
				rules = [...rules, rule];
				return route.fulfill({ status: 201, json: rule });
			}
			if (method === "DELETE") {
				rules = rules.filter((r) => r.id !== id);
				return route.fulfill({ status: 204 });
			}
			const change = body as RuleChange;
			await new Promise((resolve) => setTimeout(resolve, delay));
			if (!rules.some((r) => r.id === id)) {
				return route.fulfill({
					status: 404,
					contentType: "application/problem+json",
					json: { code: "not_found", detail: "Not Found" },
				});
			}
			if (failing) {
				return route.fulfill({
					status: 500,
					contentType: "application/problem+json",
					json: { code: "internal_error", detail: "Internal error" },
				});
			}
			if (
				change.params &&
				"terms" in change.params &&
				change.params.terms.includes("/[a-/")
			) {
				return route.fulfill({
					status: 422,
					contentType: "application/problem+json",
					json: {
						code: "invalid_pattern",
						detail: "/[a-/: unterminated character set at position 3",
						said: "/[a-/: unterminated character set at position 3",
					},
				});
			}
			rules = rules.map((r) =>
				r.id === id
					? {
							...r,
							params: change.params ?? r.params,
							scope: change.scope ?? r.scope,
							enabled: change.enabled ?? r.enabled,
						}
					: r,
			);
			return route.fulfill({ json: rules.find((r) => r.id === id) });
		},
	);
	await page.goto("/settings#sources");
	return requests;
}

function rule(page: Page, name: string) {
	return page.getByRole("region", { name });
}

test("each rule shows its switch, parameters, scope and count", async ({
	page,
}) => {
	await serveRules(page, [DEFAULT_RULE, TITLES, DOMAINS]);
	const old = rule(page, "Too old when first seen");
	await expect(old.getByRole("switch", { name: "On" })).toBeChecked();
	await expect(old.getByRole("textbox", { name: "Days" })).toHaveValue("14");
	await expect(old).toContainText("Every source");
	await expect(old).toContainText("Hid no article in the last 30 days.");
	const titles = rule(page, "Title keywords or regex");
	await expect(titles.getByRole("row", { name: "#sponso" })).toBeVisible();
	await expect(titles.getByRole("row", { name: "Korben" })).toBeVisible();
	await expect(titles).toContainText("Hid 4 articles in the last 30 days.");
	const domains = rule(page, "Blocked domains");
	await expect(domains.getByRole("switch", { name: "On" })).not.toBeChecked();
	await expect(
		domains.getByRole("row", { name: "Every Hacker News source" }),
	).toBeVisible();
});

test("the switch and the days save at once", async ({ page }) => {
	const requests = await serveRules(page, [DEFAULT_RULE]);
	const old = rule(page, "Too old when first seen");
	await old.getByRole("switch", { name: "On" }).press("Space");
	await expect(old.getByRole("switch", { name: "On" })).not.toBeChecked();
	const days = old.getByRole("textbox", { name: "Days" });
	await days.fill("0");
	await expect(old.getByText("Enter a whole number of days")).toBeVisible();
	await days.press("Enter");
	await days.fill("30");
	await days.press("Enter");
	await expect.poll(() => requests.length).toBe(2);
	expect(requests.map((r) => r.body)).toEqual([
		{ enabled: false },
		{ params: { days: 30 } },
	]);
});

test("changes to a rule are sent one at a time, in order", async ({ page }) => {
	// Each press comes while the change before it is still on its way, and
	// before the page has shown the press before it.
	const requests = await serveRules(page, [DEFAULT_RULE], { delay: 300 });
	const toggle = rule(page, "Too old when first seen").getByRole("switch");
	await toggle.evaluate((input: HTMLInputElement) => {
		input.click();
		input.click();
		input.click();
	});
	await expect.poll(() => requests.length).toBe(3);
	expect(requests.map((r) => r.body)).toEqual([
		{ enabled: false },
		{ enabled: true },
		{ enabled: false },
	]);
	await expect(toggle).not.toBeChecked();
});

test("a refused change goes back and is reported", async ({ page }) => {
	await serveRules(page, [DEFAULT_RULE], { failing: true });
	const old = rule(page, "Too old when first seen");
	const toggle = old.getByRole("switch");
	await toggle.press("Space");
	await expect(page.getByText("Couldn't save the setting.")).toBeVisible();
	await expect(toggle).toBeChecked();
	const days = old.getByRole("textbox", { name: "Days" });
	await days.fill("30");
	await days.press("Enter");
	await expect(
		old.getByText("Feedora failed to handle this. Try again."),
	).toBeVisible();
	await expect(days).toHaveValue("30");
});

test("the days are saved once for Enter then leaving the field", async ({
	page,
}) => {
	const requests = await serveRules(page, [DEFAULT_RULE]);
	const days = rule(page, "Too old when first seen").getByRole("textbox", {
		name: "Days",
	});
	await days.fill("21");
	await days.press("Enter");
	await days.press("Tab");
	await expect.poll(() => requests.length).toBe(1);
	await page.waitForTimeout(200);
	expect(requests.map((r) => r.body)).toEqual([{ params: { days: 21 } }]);
});

test("the days are saved once when the field is left as the answer comes", async ({
	page,
}) => {
	const requests = await serveRules(page, [DEFAULT_RULE]);
	const days = rule(page, "Too old when first seen").getByRole("textbox", {
		name: "Days",
	});
	await days.fill("21");
	// Leaves the field once the answer is read, before the page shows it:
	// microtasks run before React renders, which it does in a task.
	await page.evaluate(() => {
		const send = window.fetch;
		window.fetch = async (...args) => {
			const response = await send(...args);
			if (args[1]?.method?.toUpperCase() === "PATCH") {
				void response
					.clone()
					.json()
					.then(async () => {
						for (let i = 0; i < 50; i += 1) await null;
						(document.activeElement as HTMLElement | null)?.blur();
					});
			}
			return response;
		};
	});
	await days.press("Enter");
	await expect.poll(() => requests.length).toBeGreaterThan(0);
	await page.waitForTimeout(200);
	expect(requests.map((r) => r.body)).toEqual([{ params: { days: 21 } }]);
	await expect(days).toHaveValue("21");
});

test("keywords are added on Enter, refused ones explained, and removed", async ({
	page,
}) => {
	const requests = await serveRules(page, [TITLES]);
	const titles = rule(page, "Title keywords or regex");
	const field = titles.getByRole("textbox", {
		name: "Keywords or regular expressions",
	});
	await field.fill("/[a-/");
	await field.press("Enter");
	await expect(titles.getByText("unterminated character set")).toBeVisible();
	await expect(field).toHaveValue("/[a-/");
	await field.fill("[hiring]");
	await field.press("Enter");
	await expect(titles.getByRole("row", { name: "[hiring]" })).toBeVisible();
	await expect(field).toHaveValue("");
	// From the keyboard, as a chip list offers.
	await titles.getByRole("row", { name: "#sponso" }).focus();
	await page.keyboard.press("Delete");
	await expect(titles.getByRole("row", { name: "#sponso" })).toHaveCount(0);
	expect(requests.map((r) => r.body)).toEqual([
		{ params: { terms: ["#sponso", "/[a-/"] } },
		{ params: { terms: ["#sponso", "[hiring]"] } },
		{ params: { terms: ["[hiring]"] } },
	]);
});

test("the scope adds a source picked by search and removes it", async ({
	page,
}) => {
	const requests = await serveRules(page, [DEFAULT_RULE]);
	const old = rule(page, "Too old when first seen");
	const picker = old.getByRole("combobox", {
		name: "Limit to a source kind or source",
	});
	await picker.fill("korb");
	await page.getByRole("option", { name: "Korben" }).click();
	await expect(old.getByRole("row", { name: "Korben" })).toBeVisible();
	await expect(picker).toHaveValue("");
	await old
		.getByRole("row", { name: "Korben" })
		.getByRole("button", { name: "Remove" })
		.click();
	await expect(old).toContainText("Every source");
	expect(requests.map((r) => r.body)).toEqual([
		{ scope: { kinds: [], sources: [3] } },
		{ scope: { kinds: [], sources: [] } },
	]);
});

test("Add rule adds one of the kind chosen and focuses it", async ({
	page,
}) => {
	const requests = await serveRules(page, [DEFAULT_RULE]);
	await page.getByRole("button", { name: "Add rule" }).click();
	await page.getByRole("menuitem", { name: "Blocked domains" }).click();
	const domains = rule(page, "Blocked domains");
	await expect(domains.getByRole("textbox", { name: "Domains" })).toBeFocused();
	expect(requests.map((r) => r.body)).toEqual([
		{ kind: "domain", params: { domains: [] }, enabled: false },
	]);
	// Off until its fields are set, and says so.
	await expect(domains.getByRole("switch", { name: "On" })).not.toBeChecked();
	await expect(domains).toContainText("Off: it hides nothing until");
	await domains.getByRole("switch", { name: "On" }).press("Space");
	await expect(domains).toContainText("Hid no article in the last 30 days.");
});

test("deleting a rule asks whether to show what it hid", async ({ page }) => {
	const requests = await serveRules(page, [DEFAULT_RULE, TITLES]);
	const titles = rule(page, "Title keywords or regex");
	await titles.getByRole("button", { name: "Delete rule" }).click();
	const dialog = page.getByRole("alertdialog", { name: "Delete this rule?" });
	await expect(dialog).toHaveAccessibleDescription(/in the last 30 days: 4/);
	await expect(
		dialog.getByRole("button", { name: "Delete, keep hidden" }),
	).toBeVisible();
	await dialog.getByRole("button", { name: "Delete and show them" }).click();
	await expect(titles).toHaveCount(0);
	await expect(page.getByRole("button", { name: "Add rule" })).toBeFocused();
	// A rule that hid nothing only asks to confirm.
	await rule(page, "Too old when first seen")
		.getByRole("button", { name: "Delete rule" })
		.click();
	await expect(dialog).toContainText("It hid no article");
	await dialog.getByRole("button", { name: "Delete rule" }).click();
	await expect(rule(page, "Too old when first seen")).toHaveCount(0);
	expect(
		requests.map((r) => `${r.method} ${r.url.pathname}${r.url.search}`),
	).toEqual([
		"DELETE /api/filters/2?restore=true",
		"DELETE /api/filters/1?restore=true",
	]);
});

test("a delete waits for the rule's change on its way", async ({ page }) => {
	const requests = await serveRules(page, [DEFAULT_RULE], { delay: 300 });
	const old = rule(page, "Too old when first seen");
	const changed = page.waitForResponse((r) => r.request().method() === "PATCH");
	await old.getByRole("switch").press("Space");
	await old.getByRole("button", { name: "Delete rule" }).click();
	await page
		.getByRole("alertdialog")
		.getByRole("button", { name: "Delete rule" })
		.click();
	await expect(old).toHaveCount(0);
	expect((await changed).ok()).toBe(true);
	expect(requests.map((r) => r.method)).toEqual(["PATCH", "DELETE"]);
	await expect(page.getByText("Couldn't save the setting.")).toHaveCount(0);
});

test("a rule changed or deleted offline stays as it was", async ({ page }) => {
	const requests = await serveRules(page, [DEFAULT_RULE]);
	const old = rule(page, "Too old when first seen");
	await expect(old.getByRole("switch")).toBeChecked();
	await goOffline(page);
	await old.getByRole("switch").press("Space");
	await expect(page.getByText("Can't reach Feedora")).toBeVisible();
	await expect(old.getByRole("switch")).toBeChecked();
	await old.getByRole("button", { name: "Delete rule" }).click();
	const dialog = page.getByRole("alertdialog", { name: "Delete this rule?" });
	await dialog.getByRole("button", { name: "Delete rule" }).click();
	await expect(dialog).toContainText("Feedora can't be reached.");
	await dialog.getByRole("button", { name: "Cancel" }).click();
	await expect(dialog).toBeHidden();

	await goOnline(page);
	await expect(old.getByRole("switch")).toBeChecked();
	expect(requests).toEqual([]);
});

for (const [layout, size] of Object.entries({
	desktop: { width: 1280, height: 800 },
	phone: { width: 412, height: 800 },
})) {
	test(`the filter rules have no accessibility violations on the ${layout}`, async ({
		page,
		isMobile,
	}) => {
		// Checked on its device: a desktop has a mouse, a phone a touch screen.
		test.skip(isMobile === (layout === "desktop"), "checked on its device");
		await page.setViewportSize(size);
		await serveRules(page, [DEFAULT_RULE, TITLES, DOMAINS]);
		await expect(rule(page, "Blocked domains")).toBeVisible();
		await expectAccessibleInBothSchemes(page);
	});
}
