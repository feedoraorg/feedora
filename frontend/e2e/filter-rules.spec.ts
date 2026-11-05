import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import type { NewRule, Rule, RuleChange, Source } from "../src/lib/apiTypes";
import { settled } from "./settled";
import { DEFAULT_RULE, serveStatus } from "./status";

// The app targets WCAG 2.2 AA.
const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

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
		icon_url: null,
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
    "/(a+)+/" refused as it refuses it, or every change with `failing`, each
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
				change.params.terms.includes("/(a+)+/")
			) {
				return route.fulfill({
					status: 422,
					contentType: "application/problem+json",
					json: {
						code: "invalid_pattern",
						detail: "/(a+)+/: a repeat inside a repeat isn't allowed",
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

test("each rule shows its switch, parameters and count", async ({ page }) => {
	await serveRules(page, [DEFAULT_RULE, TITLES, DOMAINS]);
	const old = rule(page, "Too old when first seen");
	await expect(old.getByRole("switch", { name: "On" })).toBeChecked();
	await expect(old.getByRole("textbox", { name: "Days" })).toHaveValue("14");
	await expect(old).toContainText("Hid no article in the last 30 days.");
	const titles = rule(page, "Title keywords or regex");
	await expect(titles.getByRole("row", { name: "#sponso" })).toBeVisible();
	await expect(titles).toContainText("Hid 4 articles in the last 30 days.");
	const domains = rule(page, "Blocked domains");
	await expect(domains.getByRole("switch", { name: "On" })).not.toBeChecked();
	await expect(domains.getByRole("row", { name: "youtube.com" })).toBeVisible();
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
	await expect(old.getByText("Internal error")).toBeVisible();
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

test("keywords are added on Enter, refused ones explained, and removed", async ({
	page,
}) => {
	const requests = await serveRules(page, [TITLES]);
	const titles = rule(page, "Title keywords or regex");
	const field = titles.getByRole("textbox", {
		name: "Keywords or regular expressions",
	});
	await field.fill("/(a+)+/");
	await field.press("Enter");
	await expect(titles.getByText("a repeat inside a repeat")).toBeVisible();
	await expect(field).toHaveValue("/(a+)+/");
	await field.fill("[hiring]");
	await field.press("Enter");
	await expect(titles.getByRole("row", { name: "[hiring]" })).toBeVisible();
	await expect(field).toHaveValue("");
	// From the keyboard, as a chip list offers.
	await titles.getByRole("row", { name: "#sponso" }).focus();
	await page.keyboard.press("Delete");
	await expect(titles.getByRole("row", { name: "#sponso" })).toHaveCount(0);
	expect(requests.map((r) => r.body)).toEqual([
		{ params: { terms: ["#sponso", "/(a+)+/"] } },
		{ params: { terms: ["#sponso", "[hiring]"] } },
		{ params: { terms: ["[hiring]"] } },
	]);
});

for (const [layout, size] of Object.entries({
	desktop: { width: 1280, height: 800 },
	phone: { width: 412, height: 800 },
})) {
	for (const colorScheme of ["light", "dark"] as const) {
		test(`the filter rules have no accessibility violations on the ${layout} (${colorScheme})`, async ({
			page,
		}) => {
			await page.setViewportSize(size);
			await page.emulateMedia({ colorScheme });
			await serveRules(page, [DEFAULT_RULE, TITLES, DOMAINS]);
			await expect(rule(page, "Blocked domains")).toBeVisible();
			await page.evaluate(() => document.fonts.ready);
			await settled(page);
			const results = await new AxeBuilder({ page })
				.withTags(WCAG_TAGS)
				.analyze();
			expect(results.violations).toEqual([]);
		});
	}
}
