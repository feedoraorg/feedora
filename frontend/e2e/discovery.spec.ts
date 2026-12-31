// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import type {
	Latest,
	Preview,
	Proposal,
	Source,
	Status,
} from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { settled } from "./settled";
import { serveStatus } from "./status";

const PAGE_URL = "https://news.example.com/latest";

const WEB: Source = {
	id: 5,
	kind: "web",
	url: PAGE_URL,
	title: "My news",
	feed_title: "My news",
	custom_title: null,
	text_from: "page",
	status: "active",
	unread: 0,
	error_since: null,
	last_error: null,
	last_new_at: null,
	fetched: true,
	icon_url: null,
	rules: {
		model: "gpt-5",
		written_at: "2026-11-02T10:00:00Z",
		changed_since: null,
		finds_fewer: false,
		via_browser: false,
		signed_out_since: null,
	},
	text_choice: false,
	category_id: null,
	in_stream: true,
	auto_summaries: false,
	turned_off: false,
	login_refused: false,
};

function proposal(fields: Partial<Proposal>): Proposal {
	return {
		id: 3,
		url: PAGE_URL,
		source_id: null,
		via_browser: false,
		status: "running",
		step: "fetching",
		confirm: null,
		result: null,
		error: null,
		created_at: "2026-11-20T10:00:00Z",
		...fields,
	};
}

const FOUND = proposal({
	status: "ready",
	step: null,
	result: {
		url: PAGE_URL,
		as_browser: false,
		feeds: [
			{
				id: "1f0c5a7e9b2d4c63",
				name: "Example News",
				pattern: "Each article is an article element with the class post.",
				rules: {
					item: "//article[contains(@class, 'post')]",
					link: ".//h2/a",
					date: ".//time/@datetime",
					next: "//a[@rel='next']",
				},
				count: 24,
				fields: ["date", "author"],
				has_next: true,
				headlines: [1, 2, 3, 4, 5].map((n) => ({
					title: `The council votes on budget number ${n}`,
					url: `${PAGE_URL}/a/${n}`,
					published_at: `2026-11-1${n}T08:00:00Z`,
				})),
				samples: [
					{
						title: "The council votes on budget number 1",
						url: `${PAGE_URL}/a/1`,
						content: "page",
						length: 4200,
					},
				],
			},
			{
				id: "8a4e2b9d0c7f1e35",
				name: "Example News: opinion",
				pattern: "Each column is a list item of the opinion box.",
				rules: { item: "//aside//li", link: "./a" },
				count: 4,
				untitled: 1,
				fields: [],
				has_next: false,
				headlines: [
					{
						title: "Why budgets matter",
						url: `${PAGE_URL}/o/1`,
						published_at: null,
					},
				],
				samples: [
					{
						title: "Why budgets matter",
						url: `${PAGE_URL}/o/1`,
						content: "paywall",
						length: 300,
					},
				],
			},
		],
		other: ["https://news.example.com/blog"],
		tokens: 14200,
		cost: 0.05,
		model: "gpt-5",
		prompt_hash: "abc",
	},
});

/** Serves a page without a feed and its analysis as the backend does: each
    `GET` gives the next of `steps`, then the last. Records what was sent. */
async function serve(
	page: Page,
	analysis: Proposal[],
	configured = true,
	sources: Source[] = [
		{
			...WEB,
			id: 1,
			kind: "rss",
			title: "A blog",
			feed_title: "A blog",
			rules: null,
			text_choice: true,
			category_id: null,
			in_stream: true,
			auto_summaries: false,
			turned_off: false,
			login_refused: false,
		},
	],
	status: Partial<Status> = {},
	/** The analysis a request through the signed-in browser gives. */
	viaBrowser: Proposal[] = analysis,
) {
	let steps = analysis;
	const sent: { method: string; path: string; body: unknown }[] = [];
	let current: Proposal | null = null;
	let asked = 0;
	await serveStatus(page, status, sources);
	await page.route("/api/sources/preview", (route) =>
		route.fulfill({
			status: 422,
			contentType: "application/problem+json",
			json: { status: 422, code: "no_feed_found", detail: "No feed" },
		}),
	);
	await page.route(/\/api\/sources\/discover/, (route) => {
		const request = route.request();
		const path = new URL(request.url()).pathname;
		if (request.method() === "GET") {
			if (current) current = steps[Math.min(asked++, steps.length - 1)] ?? null;
			const latest: Latest = {
				proposal: current,
				sent_to: configured ? { provider: "OpenRouter", model: "gpt-5" } : null,
			};
			return route.fulfill({ json: latest });
		}
		sent.push({
			method: request.method(),
			path: path + new URL(request.url()).search,
			body: request.postDataJSON(),
		});
		if (request.method() === "DELETE") {
			const feed = new URL(request.url()).searchParams.get("feed");
			const result = current?.result;
			// One list of a proposal, or the whole of it.
			if (feed === null || !current || !result) current = null;
			else {
				const feeds = result.feeds.filter((kept) => kept.id !== feed);
				steps = [{ ...current, result: { ...result, feeds } }];
			}
			return route.fulfill({ status: 204 });
		}
		if (path.endsWith("/add")) {
			current = null;
			return route.fulfill({ status: 201, json: WEB });
		}
		asked = 0;
		steps = request.postDataJSON()?.via_browser ? viaBrowser : analysis;
		current = proposal({ source_id: analysis[0]?.source_id ?? null });
		return route.fulfill({ status: 202, json: current });
	});
	return sent;
}

async function paste(page: Page, isMobile: boolean) {
	await page.goto("/");
	await expect(page.getByRole("heading", { name: "Stream" })).toBeVisible();
	if (isMobile) {
		await page.getByRole("button", { name: "Show sidebar" }).click();
	}
	await page.getByRole("button", { name: "Add source" }).click();
	const dialog = page.getByRole("dialog", { name: "Add a source" });
	await dialog.getByRole("textbox", { name: "Address" }).fill(PAGE_URL);
	await dialog.getByRole("button", { name: "Preview" }).click();
	return dialog;
}

test("finds the articles of a page without a feed and adds a list", async ({
	page,
	isMobile,
}) => {
	const sent = await serve(page, [
		proposal({}),
		proposal({ step: "analyzing" }),
		FOUND,
	]);
	const dialog = await paste(page, isMobile);

	await expect(
		dialog.getByText("sends this page's outline and headlines to OpenRouter"),
	).toBeVisible();
	await dialog.getByRole("button", { name: "Find articles with AI" }).click();
	await expect(dialog.getByText("Looking for articles…")).toBeVisible();

	const card = dialog.getByRole("article").first();
	await expect(
		card.getByText(
			"24 articles on this page, with dates and authors · more pages",
		),
	).toBeVisible();
	await expect(card.getByText("Full article text")).toBeVisible();
	await expect(card.getByRole("listitem")).toHaveCount(5);
	await expect(
		dialog.getByText("Subscriber articles: the site gives only part of them"),
	).toBeVisible();
	// The opinion box has no dates: its back catalogue would all be new.
	await expect(
		dialog.getByText("No dates: all 4 articles will arrive as new."),
	).toBeVisible();
	await expect(
		dialog.getByText(
			"1 article has no headline of its own: its address is shown.",
		),
	).toBeVisible();
	await expect(dialog.getByText("Used 14,200 tokens, $0.05")).toBeVisible();
	await card.getByRole("button", { name: "Rules" }).click();
	await expect(card.getByText(".//h2/a")).toBeVisible();
	// The dialog alone: the announcer still holds the buttons of the form
	// it replaced, for a few seconds.
	await expectAccessibleInBothSchemes(page, {
		include: '[role="dialog"]',
		screenshot: "discovery",
	});

	await card.getByRole("textbox", { name: "Name" }).fill("My news");
	await card.getByRole("button", { name: "Add", exact: true }).click();
	await expect(dialog).toBeHidden();
	expect(sent).toEqual([
		{
			method: "POST",
			path: "/api/sources/discover",
			body: { url: PAGE_URL },
		},
		{
			method: "POST",
			path: "/api/sources/discover/3/add",
			body: { feed: "1f0c5a7e9b2d4c63", name: "My news" },
		},
	]);
});

test("the dialog keeps its size and place from the address to the review", async ({
	page,
	isMobile,
}) => {
	await serve(page, [proposal({}), proposal({ step: "analyzing" }), FOUND]);
	await page.goto("/");
	if (isMobile) {
		await page.getByRole("button", { name: "Show sidebar" }).click();
	}
	await page.getByRole("button", { name: "Add source" }).click();
	const dialog = page.getByRole("dialog", { name: "Add a source" });
	const address = dialog.getByRole("textbox", { name: "Address" });
	await expect(address).toBeFocused();
	await settled(page);
	const box = await dialog.boundingBox();
	const field = await address.boundingBox();
	const unmoved = async () => {
		expect(await dialog.boundingBox()).toEqual(box);
		expect(await address.boundingBox()).toEqual(field);
	};
	// Where the one action to take next ends, whatever its name is.
	const corner = async (name: string) => {
		const button = await dialog
			.getByRole("button", { name, exact: true })
			.boundingBox();
		return button && [button.x + button.width, button.y + button.height];
	};
	const next = await corner("Preview");

	// The steps, with what Preview found.
	await address.fill(PAGE_URL);
	await dialog.getByRole("button", { name: "Preview" }).click();
	await expect(dialog.getByText("This page has no feed.")).toBeVisible();
	await unmoved();
	await expect(dialog.getByRole("button", { name: "Preview" })).toHaveCount(0);
	expect(await corner("Find articles with AI")).toEqual(next);

	// The analysis, as the step it is, under the address it reads.
	await dialog.getByRole("button", { name: "Find articles with AI" }).click();
	await expect(dialog.getByText("Looking for articles…")).toBeVisible();
	await expect(dialog.getByText("Find articles with AI")).toBeVisible();
	await expect(address).toHaveValue(PAGE_URL);
	await unmoved();

	// The review scrolls between the address and the actions, which stay.
	await expect(dialog.getByRole("article")).toHaveCount(2);
	await unmoved();
	const close = dialog.getByRole("button", { name: "Close" });
	const actions = await close.boundingBox();
	await dialog
		.getByRole("article")
		.last()
		.getByRole("button", { name: "Dismiss" })
		.scrollIntoViewIfNeeded();
	await unmoved();
	expect(await close.boundingBox()).toEqual(actions);
	await expect(close).toBeInViewport({ ratio: 1 });
});

test("shows a finished analysis again, and another page of the site", async ({
	page,
	isMobile,
}) => {
	const sent = await serve(page, [FOUND]);
	const dialog = await paste(page, isMobile);
	await dialog.getByRole("button", { name: "Find articles with AI" }).click();
	await expect(dialog.getByRole("article")).toHaveCount(2);
	await dialog.getByRole("button", { name: "Close" }).click();

	await page.getByRole("button", { name: "Add source" }).click();
	await expect(dialog.getByRole("article")).toHaveCount(2);
	// Under the address it read, which can't change meanwhile.
	const address = dialog.getByRole("textbox", { name: "Address" });
	await expect(address).toHaveValue(PAGE_URL);
	await expect(address).toBeDisabled();
	// Dismissing one list keeps the other.
	await dialog
		.getByRole("article")
		.first()
		.getByRole("button", { name: "Dismiss" })
		.click();
	await expect(dialog.getByRole("article")).toHaveCount(1);
	expect(sent.at(-1)?.path).toBe(
		"/api/sources/discover/3?feed=1f0c5a7e9b2d4c63",
	);
	// Still dismissed when the dialog opens again.
	await dialog.getByRole("button", { name: "Close" }).click();
	await page.getByRole("button", { name: "Add source" }).click();
	await expect(dialog.getByRole("article")).toHaveCount(1);
	await dialog
		.getByRole("button", { name: "https://news.example.com/blog" })
		.click();
	await expect(dialog.getByRole("article")).toHaveCount(2);
	expect(sent.at(-1)?.body).toEqual({ url: "https://news.example.com/blog" });
});

test("a list that is a source already says so in place of Add", async ({
	page,
	isMobile,
}) => {
	await serve(page, [
		{
			...FOUND,
			result: FOUND.result && {
				...FOUND.result,
				feeds: FOUND.result.feeds.map((feed, n) =>
					n === 1 ? { ...feed, source: { id: 5, title: "My columns" } } : feed,
				),
			},
		},
	]);
	const dialog = await paste(page, isMobile);
	await dialog.getByRole("button", { name: "Find articles with AI" }).click();
	const known = dialog.getByRole("article").nth(1);
	await expect(known.getByText("Already a source: My columns")).toBeVisible();
	await expect(known.getByRole("button", { name: "Add" })).toHaveCount(0);
	await expect(known.getByRole("button", { name: "Dismiss" })).toBeVisible();
	await expect(
		dialog.getByRole("article").first().getByRole("button", { name: "Add" }),
	).toBeVisible();
});

test("a page with a feed offers Find articles with AI as its second step", async ({
	page,
	isMobile,
}) => {
	const sent = await serve(page, [FOUND]);
	const preview: Preview = {
		source: {
			kind: "rss",
			url: "https://news.example.com/feed.xml",
			title: "My news",
			icon_url: null,
			default_icon: "rss",
			headlines: [],
		},
		feeds: [],
	};
	await page.route("/api/sources/preview", (route) =>
		route.fulfill({ json: preview }),
	);
	const dialog = await paste(page, isMobile);
	await expect(dialog.getByRole("region", { name: "Preview" })).toBeVisible();

	// The footer holds buttons alone, on one row.
	const footer = ["Cancel", "Save this page instead", "Add"].map((name) =>
		dialog.getByRole("button", { name, exact: true }),
	);
	const tops = await Promise.all(
		footer.map(async (button) => (await button.boundingBox())?.y),
	);
	expect(new Set(tops).size).toBe(1);
	const steps = dialog.getByRole("list", { name: "Ways to add it" });
	await expect(steps.getByRole("listitem")).toHaveCount(2);
	await expect(steps.getByRole("listitem").nth(1)).toContainText(
		"Not the articles you want?",
	);
	const find = steps.getByRole("button", { name: "Find articles with AI" });
	expect((await find.boundingBox())?.y).toBeLessThan(tops[0] ?? 0);
	await expectAccessibleInBothSchemes(page, {
		include: '[role="dialog"]',
		screenshot: "find-instead",
	});
	await find.click();
	await expect(dialog.getByRole("article")).toHaveCount(2);
	expect(sent).toEqual([
		{ method: "POST", path: "/api/sources/discover", body: { url: PAGE_URL } },
	]);
});

test("a site that refuses Feedora is analyzed with the browser at once", async ({
	page,
	isMobile,
}) => {
	const sent = await serve(
		page,
		[FOUND],
		undefined,
		undefined,
		{ browser: "ready" },
		[proposal({ via_browser: true, step: "waiting" }), FOUND],
	);
	await page.route("/api/sources/preview", (route) =>
		route.fulfill({
			status: 502,
			contentType: "application/problem+json",
			json: {
				status: 502,
				code: "source_refused",
				detail: "This site doesn't allow feed readers.",
			},
		}),
	);
	const dialog = await paste(page, isMobile);
	const steps = dialog.getByRole("list", { name: "Ways to add it" });
	await expect(steps.getByRole("listitem")).toHaveCount(3);
	await expect(steps.getByRole("listitem").first()).toContainText(
		"This site doesn't allow feed readers",
	);
	await expect(steps.getByRole("listitem").nth(1)).toContainText(
		"Feedora can't read this page by itself.",
	);
	// A site that refuses feed readers needs the browser, not a sign-in.
	await expect(steps.getByRole("listitem").nth(2)).toContainText(
		"for a page that refuses feed readers",
	);
	await expect(steps.getByRole("listitem").nth(2)).toContainText(
		"Sign in first only if the page shows its articles to an account alone.",
	);
	await expect(
		dialog.getByRole("button", { name: "Find articles with AI" }),
	).toHaveCount(0);
	await expect(
		dialog.getByRole("button", { name: "Save as article" }),
	).toHaveCount(0);
	await expect(
		dialog.getByRole("button", { name: "Sign in first" }),
	).toBeVisible();
	await expectAccessibleInBothSchemes(page, { include: '[role="dialog"]' });
	await dialog
		.getByRole("button", { name: "Analyze with the browser" })
		.click();
	await expect(dialog.getByRole("article")).toHaveCount(2);
	expect(sent).toEqual([
		{
			method: "POST",
			path: "/api/sources/discover",
			body: { url: PAGE_URL, via_browser: true },
		},
	]);
});

test("a slow preview says it runs, and Stop keeps the address", async ({
	page,
	isMobile,
}) => {
	await page.clock.install();
	await serve(page, [FOUND]);
	await page.route("/api/sources/preview", () => {
		// Never answers.
	});
	const dialog = await paste(page, isMobile);
	const first = dialog
		.getByRole("list", { name: "Ways to add it" })
		.getByRole("listitem")
		.first();
	await expect(first).toContainText("Looking for a feed…");
	await expect(first).not.toContainText("Some sites answer slowly.");
	await page.clock.runFor(5_000);
	await expect(first).toContainText("Some sites answer slowly.");
	await first.getByRole("button", { name: "Stop" }).click();
	await expect(first).not.toContainText("Looking for a feed…");
	const field = dialog.getByRole("textbox", { name: "Address" });
	await expect(field).toHaveValue(PAGE_URL);
	await expect(field).toBeFocused();
	await expect(dialog.getByRole("button", { name: "Preview" })).toBeEnabled();
});

test("says why a page can't be read, and goes back to the form", async ({
	page,
	isMobile,
}) => {
	const sent = await serve(page, [
		proposal({
			status: "failed",
			step: null,
			error: {
				code: "page_needs_browser",
				detail: "The page as fetched holds no list of links.",
				said: null,
			},
		}),
	]);
	const dialog = await paste(page, isMobile);
	await dialog.getByRole("button", { name: "Find articles with AI" }).click();

	await expect(
		dialog.getByText("This page builds its content in the browser."),
	).toBeVisible();
	await expect(
		dialog.getByRole("button", { name: "Save as article" }),
	).toBeVisible();
	await dialog.getByRole("button", { name: "Another address" }).click();
	// The field, which stayed in place, takes the focus the analysis had.
	await expect(dialog.getByRole("textbox", { name: "Address" })).toBeFocused();
	await expect(
		dialog.getByRole("list", { name: "Ways to add it" }),
	).toBeVisible();
	expect(sent.at(-1)).toMatchObject({
		method: "DELETE",
		path: "/api/sources/discover/3",
	});
});

test("a page built in the browser is analyzed again through it", async ({
	page,
	isMobile,
}) => {
	const failed = proposal({
		status: "failed",
		step: null,
		error: {
			code: "page_needs_browser",
			detail: "The page as fetched holds no list of links.",
			said: null,
		},
	});
	const read = FOUND.result && {
		...FOUND,
		via_browser: true,
		result: {
			...FOUND.result,
			via_browser: true,
			feeds: FOUND.result.feeds.map((feed) => ({ ...feed, samples: [] })),
		},
	};
	if (!read) throw new Error("FOUND has a result");
	const sent = await serve(
		page,
		[failed],
		undefined,
		undefined,
		{ browser: "ready" },
		[proposal({ via_browser: true, step: "waiting" }), read],
	);
	const dialog = await paste(page, isMobile);
	await dialog.getByRole("button", { name: "Find articles with AI" }).click();
	await dialog
		.getByRole("button", { name: "Analyze with the browser" })
		.click();
	// A sign-in left open holds the browser: the dialog says what it waits for.
	await expect(
		dialog.getByText(
			"Waiting for the signed-in browser. If a sign-in is open, press Done there.",
		),
	).toBeVisible();

	await expect(
		dialog.getByText("Read through the signed-in browser").first(),
	).toBeVisible();
	await expect(dialog.getByText("Text from the list").first()).toBeVisible();
	expect(sent.at(-1)).toMatchObject({
		method: "POST",
		path: "/api/sources/discover",
		body: { via_browser: true, proposal_id: 3 },
	});
	await expectAccessibleInBothSchemes(page, {
		include: '[role="dialog"]',
		screenshot: "discovery-browser",
	});
});

test("a page the browser read in vain says the browser was tried", async ({
	page,
	isMobile,
}) => {
	const failed = (via_browser: boolean) =>
		proposal({
			status: "failed",
			step: null,
			via_browser,
			error: {
				code: "page_needs_browser",
				detail: "The page holds no list of links.",
				said: null,
			},
		});
	await serve(
		page,
		[failed(false)],
		undefined,
		undefined,
		{ browser: "ready" },
		[failed(true)],
	);
	const dialog = await paste(page, isMobile);
	await dialog.getByRole("button", { name: "Find articles with AI" }).click();
	await dialog
		.getByRole("button", { name: "Analyze with the browser" })
		.click();

	await expect(
		dialog.getByText(
			"The page shows no list of links, even in the signed-in browser.",
		),
	).toBeVisible();
	await expect(
		dialog.getByRole("button", { name: "Analyze with the browser" }),
	).toHaveCount(0);
});

test("a page that asks to sign in offers to sign in first", async ({
	page,
	isMobile,
}) => {
	await serve(
		page,
		[
			proposal({
				status: "failed",
				step: null,
				error: {
					code: "needs_sign_in",
					detail: "This page asks to sign in.",
					said: null,
				},
			}),
		],
		undefined,
		undefined,
		{ browser: "ready" },
	);
	await page.route("/api/browser/sign-in", (route) =>
		route.fulfill({ status: 503, json: { code: "browser_unreachable" } }),
	);
	const dialog = await paste(page, isMobile);
	await dialog.getByRole("button", { name: "Find articles with AI" }).click();
	await expect(
		dialog.getByRole("button", { name: "Analyze with the browser" }),
	).toBeVisible();
	await dialog.getByRole("button", { name: "Sign in first" }).click();
	await expect(page).toHaveURL(
		`/sign-in?${new URLSearchParams({ url: PAGE_URL })}`,
	);
	await expect(dialog).toHaveCount(0);
});

test("without the browser, a page built in it offers no second try", async ({
	page,
	isMobile,
}) => {
	await serve(page, [
		proposal({
			status: "failed",
			step: null,
			error: {
				code: "needs_sign_in",
				detail: "This page asks to sign in.",
				said: null,
			},
		}),
	]);
	const dialog = await paste(page, isMobile);
	await dialog.getByRole("button", { name: "Find articles with AI" }).click();

	await expect(dialog.getByText("This page asks to sign in.")).toBeVisible();
	await expect(
		dialog.getByRole("button", { name: "Analyze with the browser" }),
	).toHaveCount(0);
});

test("without a model, points to the settings", async ({ page, isMobile }) => {
	await serve(page, [], false);
	const dialog = await paste(page, isMobile);

	await expect(
		dialog.getByText("To find its articles with AI, set up a model:"),
	).toBeVisible();
	await expect(dialog.getByRole("link", { name: "AI models" })).toBeVisible();
	await expect(
		dialog.getByRole("button", { name: "Find articles with AI" }),
	).toBeHidden();
	await expect(
		dialog.getByRole("button", { name: "Save as article" }),
	).toBeVisible();
});

test("a page that changed is analyzed again for new rules", async ({
	page,
	isMobile,
}) => {
	const changed: Source = {
		...WEB,
		rules: {
			model: "gpt-5",
			written_at: "2026-11-02T10:00:00Z",
			changed_since: "2026-11-18T09:00:00Z",
			finds_fewer: true,
			via_browser: false,
			signed_out_since: null,
		},
	};
	const again = { ...FOUND, source_id: WEB.id };
	const sent = await serve(page, [again], true, [changed]);
	await page.route("/api/sources/stats", (route) =>
		route.fulfill({ json: [] }),
	);
	await page.goto("/source/5");

	const notice = page.getByRole("region", { name: "Source problem" });
	await expect(notice).toContainText(
		"The page changed: no article found since Nov 18, 2026.",
	);
	if (isMobile) {
		await page.getByRole("button", { name: "Show sidebar" }).click();
		await expect(
			page.getByRole("img", { name: "The page changed" }),
		).toBeVisible();
		await page.keyboard.press("Escape");
	} else {
		await expect(
			page.getByRole("img", { name: "The page changed" }),
		).toBeVisible();
	}
	await expectAccessibleInBothSchemes(page, { screenshot: "page-changed" });

	await notice.getByRole("button", { name: "Analyze again" }).click();
	const dialog = page.getByRole("region", { name: "Source details" });
	await expect(
		dialog.getByText("sends this page's outline and headlines to OpenRouter"),
	).toBeVisible();
	await dialog.getByRole("button", { name: "Cancel" }).click();
	await expect(
		dialog.getByRole("button", { name: "Analyze again" }),
	).toBeFocused();
	await expect(
		dialog.getByText(
			"Read from the page with rules written by gpt-5 on Nov 2, 2026. Finds fewer articles than when it was added.",
		),
	).toBeVisible();

	await dialog.getByRole("button", { name: "Analyze again" }).click();
	await dialog.getByRole("button", { name: "Analyze again" }).click();
	const card = dialog.getByRole("article").first();
	await expect(card.getByText("24 articles on this page")).toBeVisible();
	// The source keeps its name, and the proposal is this page's alone.
	await expect(card.getByRole("textbox", { name: "Name" })).toHaveCount(0);
	await expect(
		dialog.getByRole("button", { name: "https://news.example.com/blog" }),
	).toHaveCount(0);
	await expectAccessibleInBothSchemes(page, {
		include: '[data-pane="reader"]',
		screenshot: "analyze-again",
	});
	await card.getByRole("button", { name: "Use these rules" }).click();
	await expect(page.getByText("New rules saved.")).toBeVisible();
	await expect(dialog.getByRole("button", { name: "Fetch now" })).toBeVisible();

	// A new address goes through an analysis too.
	await dialog.getByRole("button", { name: "Edit URL" }).click();
	await dialog
		.getByRole("textbox", { name: "Address" })
		.fill("https://news.example.com/news");
	await dialog.getByRole("button", { name: "Analyze again" }).click();
	await expect(dialog.getByRole("article")).toHaveCount(2);
	expect(sent).toEqual([
		{ method: "POST", path: "/api/sources/discover", body: { source_id: 5 } },
		{
			method: "POST",
			path: "/api/sources/discover/3/add",
			body: { feed: "1f0c5a7e9b2d4c63" },
		},
		{
			method: "POST",
			path: "/api/sources/discover",
			body: { url: "https://news.example.com/news", source_id: 5 },
		},
	]);
});
