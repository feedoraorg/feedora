// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import type {
	Topic,
	TopicSuggestion,
	TopicSuggestions,
} from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { isStatus, serveStatus, status } from "./status";

const CLIMATE: TopicSuggestion = {
	id: 7,
	name: "Climate",
	description: "Global warming, heat waves and how to curb them.",
	keywords: "heat wave, CO2, IPCC",
	examples: [
		{ item_id: 1, title: "Record heat in June across Europe", belongs: true },
		{ item_id: 2, title: "The IPCC's new report", belongs: true },
		{ item_id: 3, title: "Coffee prices climb again", belongs: false },
	],
	tagged: 14,
	similar_to: null,
	automatic: false,
	created_at: "2026-11-22T08:00:00Z",
};

const CHIPS: TopicSuggestion = {
	...CLIMATE,
	id: 8,
	name: "Chips",
	description: "Processors and the companies that make them.",
	keywords: "TSMC, ARM",
	examples: [{ item_id: 4, title: "A new 2 nm plant", belongs: true }],
	tagged: null,
	similar_to: { id: 2, name: "Hardware" },
};

type Calls = { method: string; url: string; body: unknown }[];

/** Serves the suggestions, a call for new ones answering `answer` in the
    background as the server does, Add and Dismiss; records their requests.
    The status counts the pending ones. */
async function serve(
	page: Page,
	start: Partial<TopicSuggestions> = {},
	answer: () => Promise<{ status: number; json: unknown }> = async () => ({
		status: 200,
		json: [CLIMATE],
	}),
) {
	const state: TopicSuggestions = {
		suggestions: [],
		uncovered: 42,
		last_call: { tokens: 9800, cost: 0.004, at: "2026-11-21T08:00:00Z" },
		call: { running: false, found: null, error: null },
		...start,
	};
	const calls: Calls = [];
	await serveStatus(page);
	await page.route(isStatus, (route) =>
		route.fulfill({
			json: status({ topic_suggestions: state.suggestions.length }),
		}),
	);
	await page.route("/api/topics/suggestions", async (route) => {
		const method = route.request().method();
		if (method === "GET") return route.fulfill({ json: state });
		calls.push({ method, url: "/api/topics/suggestions", body: null });
		state.call = { running: true, found: null, error: null };
		void answer().then(({ status, json }) => {
			if (status === 200) {
				const found = json as TopicSuggestion[];
				state.suggestions = [...found, ...state.suggestions];
				state.call = { running: false, found: found.length, error: null };
			} else {
				const { code, detail } = json as { code: string; detail: string };
				state.call = {
					running: false,
					found: null,
					error: { code, detail, said: null },
				};
			}
		});
		return route.fulfill({ status: 202, json: state.call });
	});
	await page.route(/\/api\/topics\/suggestions\/\d+$/, (route) => {
		const id = Number(route.request().url().split("/").at(-1));
		calls.push({
			method: "DELETE",
			url: `/api/topics/suggestions/${id}`,
			body: null,
		});
		state.suggestions = state.suggestions.filter((s) => s.id !== id);
		return route.fulfill({ status: 204 });
	});
	const topics: Topic[] = [];
	await page.route("/api/topics", (route) => {
		if (route.request().method() === "GET")
			return route.fulfill({ json: topics });
		const body = route.request().postDataJSON();
		calls.push({ method: "POST", url: "/api/topics", body });
		state.suggestions = state.suggestions.filter(
			(s) => s.id !== body.suggestion_id,
		);
		const topic = {
			id: 20,
			name: body.name,
			description: body.description,
			keywords: body.keywords,
		};
		topics.push(topic);
		return route.fulfill({
			status: 201,
			json: { topic, similar_to: null },
		});
	});
	return { state, calls };
}

async function open(page: Page, isMobile: boolean) {
	await page.goto("/");
	if (isMobile)
		await page.getByRole("button", { name: "Show sidebar" }).click();
	await page
		.getByRole("navigation", { name: "Sources and views" })
		.getByRole("button", { name: /^Suggest topics/ })
		.click();
	return page.getByRole("dialog", { name: "Suggest topics" });
}

test("without a text model, the sidebar has no Suggest topics row", async ({
	page,
	isMobile,
}) => {
	await serveStatus(page);
	await page.goto("/");
	if (isMobile)
		await page.getByRole("button", { name: "Show sidebar" }).click();
	const sidebar = page.getByRole("navigation", { name: "Sources and views" });
	await expect(
		sidebar.getByRole("button", { name: "New topic" }),
	).toBeVisible();
	await expect(
		sidebar.getByRole("button", { name: /Suggest topics/ }),
	).toHaveCount(0);
});

test("Suggest topics reads the uncovered headlines and shows a card per suggestion", async ({
	page,
	isMobile,
}) => {
	let release = () => {};
	const answered = new Promise<void>((resolve) => {
		release = resolve;
	});
	const { calls } = await serve(page, { suggestions: [CHIPS] }, async () => {
		await answered;
		return { status: 200, json: [CLIMATE] };
	});
	const sidebar = await (async () => {
		await page.goto("/");
		if (isMobile)
			await page.getByRole("button", { name: "Show sidebar" }).click();
		return page.getByRole("navigation", { name: "Sources and views" });
	})();
	// Counted like unread articles.
	await expect(
		sidebar.getByRole("button", { name: "Suggest topics 1" }),
	).toBeVisible();
	// The + comes first, as in the Sources heading.
	expect(
		await sidebar
			.getByRole("button", { name: /^(New topic|Suggest topics)/ })
			.evaluateAll((buttons) =>
				buttons.map((button) => button.getAttribute("aria-label")),
			),
	).toEqual(["New topic", "Suggest topics 1"]);
	await sidebar.getByRole("button", { name: /^Suggest topics/ }).click();
	const dialog = page.getByRole("dialog", { name: "Suggest topics" });
	await expect(dialog).toContainText(
		"42 of the last 30 days' stories have no topic.",
	);
	await expect(dialog).toContainText("Used 9,800 tokens, $0.004");
	const chips = dialog.getByRole("article", { name: "Chips" });
	await expect(chips).toContainText(
		"Very close to “Hardware”: both would tag much the same articles.",
	);
	// Without the embedding model then, no count.
	await expect(chips).not.toContainText("Would tag");

	await dialog.getByRole("button", { name: "Suggest topics" }).click();
	await expect(dialog.getByRole("status")).toHaveText("Reading 42 headlines…");
	// Pressed again meanwhile, it makes no second call.
	await dialog.getByRole("button", { name: "Suggest topics" }).click();
	release();
	const climate = dialog.getByRole("article", { name: "Climate" });
	await expect(climate).toContainText("Would tag about 14 articles.");
	await expect(climate).toContainText("Keywords: heat wave, CO2, IPCC");
	await expect(
		climate.getByRole("group", { name: "Belongs" }).getByRole("checkbox"),
	).toHaveCount(2);
	await expect(
		climate
			.getByRole("group", { name: "Doesn't belong" })
			.getByRole("checkbox", { name: "Coffee prices climb again" }),
	).not.toBeChecked();
	// Newest first.
	await expect(dialog.getByRole("article")).toHaveText([/^Climate/, /^Chips/]);
	expect(calls.filter((call) => call.method === "POST")).toHaveLength(1);
	await expectAccessibleInBothSchemes(page, { screenshot: "suggestions" });
});

test("Add creates the topic with the ticked examples; Dismiss removes a card", async ({
	page,
	isMobile,
}) => {
	const { calls } = await serve(page, { suggestions: [CLIMATE, CHIPS] });
	const dialog = await open(page, isMobile);
	const climate = dialog.getByRole("article", { name: "Climate" });
	await climate
		.getByRole("checkbox", { name: "The IPCC's new report" })
		.press("Space");
	// The model's ✗ starts unticked: ticking it saves it.
	await climate
		.getByRole("checkbox", { name: "Coffee prices climb again" })
		.press("Space");
	await climate.getByRole("button", { name: "Add" }).click();
	await expect(
		page.getByText(
			"Saved “Climate”: its articles are tagged in the background.",
		),
	).toBeVisible();
	await expect(climate).toHaveCount(0);
	await dialog
		.getByRole("article", { name: "Chips" })
		.getByRole("button", { name: "Dismiss" })
		.click();
	await expect(dialog.getByRole("article")).toHaveCount(0);
	expect(calls).toEqual([
		{
			method: "POST",
			url: "/api/topics",
			body: {
				name: "Climate",
				description: CLIMATE.description,
				keywords: CLIMATE.keywords,
				examples: [
					{ item_id: 1, belongs: true },
					{ item_id: 3, belongs: false },
				],
				suggestion_id: 7,
			},
		},
		{ method: "DELETE", url: "/api/topics/suggestions/8", body: null },
	]);
});

test("Add under a taken name says so and keeps the card", async ({
	page,
	isMobile,
}) => {
	await serve(page, { suggestions: [CLIMATE] });
	await page.route("/api/topics", (route) =>
		route.request().method() === "GET"
			? route.fulfill({ json: [] })
			: route.fulfill({
					status: 409,
					contentType: "application/problem+json",
					json: { code: "topic_name_taken", detail: "Taken." },
				}),
	);
	const dialog = await open(page, isMobile);
	const climate = dialog.getByRole("article", { name: "Climate" });
	await climate.getByRole("button", { name: "Add" }).click();
	await expect(climate.getByRole("alert")).toHaveText(
		"Another topic has this name.",
	);
});

test("Review opens the editor on the ticked examples and saves the suggestion", async ({
	page,
	isMobile,
}) => {
	const { calls } = await serve(page, { suggestions: [CLIMATE] });
	const previews: unknown[] = [];
	await page.route("/api/topics/preview", (route) => {
		const body = route.request().postDataJSON();
		previews.push(body);
		return route.fulfill({
			json: {
				rows: CLIMATE.examples
					.filter((example) => body.include?.includes(example.item_id))
					.map((example) => ({
						id: example.item_id,
						title: example.title,
						published_at: null,
						first_seen_at: "2026-11-21T08:00:00Z",
						listed_at: "2026-11-21T08:00:00Z",
						sources: [{ id: 1, title: "Le Monde" }],
						tagged: example.belongs,
					})),
				tagged: 14,
				threshold: 0.15,
			},
		});
	});
	const dialog = await open(page, isMobile);
	const climate = dialog.getByRole("article", { name: "Climate" });
	// Its ✗ starts unticked: the editor shows only the ✓.
	await climate.getByRole("button", { name: "Review" }).click();
	const editor = page.getByRole("dialog", { name: "Review suggestion" });
	await expect(editor.getByRole("textbox", { name: "Name" })).toHaveValue(
		"Climate",
	);
	const preview = editor.getByRole("region", { name: "Preview" });
	await expect(preview.getByRole("button")).toHaveCount(2);
	await expectAccessibleInBothSchemes(page, { screenshot: "review" });
	// Unmarking one in the editor too.
	const report = preview.getByRole("button", { name: /The IPCC's new report/ });
	await report.click();
	await report.click();
	await editor.getByRole("button", { name: "Save" }).click();
	await expect(editor).toHaveCount(0);
	// The dialog stays for the other cards.
	await expect(dialog.getByRole("article")).toHaveCount(0);
	await expect(dialog).toBeVisible();
	await expect(page).toHaveURL("/");
	expect(previews.at(-1)).toMatchObject({ include: [1, 2] });
	expect(calls).toEqual([
		{
			method: "POST",
			url: "/api/topics",
			body: {
				name: "Climate",
				description: CLIMATE.description,
				keywords: CLIMATE.keywords,
				examples: [{ item_id: 1, belongs: true }],
				suggestion_id: 7,
			},
		},
	]);
});

test("the dialog says when every story has a topic, and when none was found", async ({
	page,
	isMobile,
}) => {
	const { state } = await serve(
		page,
		{ uncovered: 0, last_call: null },
		async () => ({ status: 200, json: [] }),
	);
	const dialog = await open(page, isMobile);
	await expect(dialog).toContainText("Every recent story has a topic.");
	await expect(
		dialog.getByRole("button", { name: "Suggest topics" }),
	).toBeDisabled();
	await expect(dialog).not.toContainText("Used");

	state.uncovered = 3;
	// Closing goes back over the dialog's history entry: the next page waits.
	const entry = await page.evaluate(() => history.state?.overlay);
	await dialog.getByRole("button", { name: "Close" }).click();
	await page.waitForFunction((open) => history.state?.overlay !== open, entry);
	const again = await open(page, isMobile);
	await again.getByRole("button", { name: "Suggest topics" }).click();
	await expect(again.getByRole("status")).toHaveText("No new topic found.");
	await expectAccessibleInBothSchemes(page, {
		screenshot: "suggestions-none",
	});
});

for (const [code, detail, message, links] of [
	[
		"ai_not_configured",
		"No text model.",
		"Set up Text generation in Settings first.",
		["AI providers", "AI models"],
	],
	[
		"ai_spending_limit",
		"Spending limit.",
		"Your AI provider refused: spending limit or credit reached.",
		[],
	],
	[
		"topic_suggestions_unusable",
		"Unusable.",
		"The model's answer couldn't be read.",
		[],
	],
] as const) {
	test(`a failed call shows ${code} with Retry`, async ({ page, isMobile }) => {
		let fails = true;
		await serve(page, {}, async () =>
			fails
				? { status: 502, json: { code, detail } }
				: { status: 200, json: [CLIMATE] },
		);
		const dialog = await open(page, isMobile);
		await dialog.getByRole("button", { name: "Suggest topics" }).click();
		const alert = dialog.getByRole("alert");
		await expect(alert).toContainText(message);
		for (const link of links)
			await expect(alert.getByRole("link", { name: link })).toBeVisible();
		if (code === "ai_not_configured")
			await expectAccessibleInBothSchemes(page, {
				screenshot: "suggestions-failed",
			});
		fails = false;
		await dialog.getByRole("button", { name: "Retry" }).click();
		await expect(
			dialog.getByRole("article", { name: "Climate" }),
		).toBeVisible();
		await expect(alert).toHaveCount(0);
	});
}
