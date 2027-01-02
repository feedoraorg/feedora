// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import type {
	AudioEstimate,
	Digest,
	DigestRow,
	Episode,
	Estimate,
	Item,
	ItemRow,
	Source,
} from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes, expectHeadingsInOrder } from "./axe";
import { isStatus, serveStatus, status } from "./status";

const SOURCE: Source = {
	id: 1,
	kind: "rss",
	url: "https://feedora.example.com/feed",
	title: "Le Monde",
	feed_title: "Le Monde",
	custom_title: null,
	text_from: "page",
	status: "active",
	unread: 3,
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

const ESTIMATE: Estimate = {
	articles: 4,
	stories: 3,
	headlines: 0,
	left_out: 0,
	tokens: 2400,
	cost: 0.0012,
	asks: false,
};

const TEXT = `Une journée dominée par la politique budgétaire.

## Le budget adopté
Le Parlement a voté le budget mardi soir. [Le Monde](feedora:item/11)

## Le climat
La COP a fixé un nouvel objectif.
[Le Monde](feedora:item/12)

## Autres titres
- La Bourse gagne 2 % après le vote. [·](feedora:item/13)`;

function story(id: number, title: string, read = false): ItemRow {
	return {
		id,
		title,
		url: `https://feedora.example.com/${id}`,
		sources: [{ id: 1, title: "Le Monde" }],
		published_at: "2026-11-20T07:00:00Z",
		first_seen_at: "2026-11-20T07:10:00Z",
		listed_at: "2026-11-20T07:00:00Z",
		read,
		starred: false,
		picked: false,
		label: null,
		story_others: 0,
		picture: null,
	};
}

const NO_AUDIO: Episode = {
	number: 1,
	kind: "whole",
	theme: null,
	status: null,
	progress: null,
	error: null,
	script: null,
	file: false,
	seconds: null,
	created_at: null,
};

const DIGEST: Digest = {
	id: 5,
	scope: { view: "source", id: 1, name: "Le Monde" },
	lang: "fr",
	model: "gpt-5-mini",
	created_at: "2026-11-20T08:00:00Z",
	articles: 2,
	text: TEXT,
	items: [11, 12, 13],
	themes: [],
	deep: false,
	stories: [
		story(11, "Le budget adopté", true),
		{
			...story(12, "La COP fixe un nouvel objectif"),
			story_others: 2,
			picture: null,
		},
		story(13, "Les marchés montent"),
	],
	unread: 2,
	audio_seconds: null,
	episodes: [NO_AUDIO],
};

const OLDER: DigestRow = {
	id: 4,
	scope: { view: "stream", id: null, name: "" },
	lang: "fr",
	model: "gpt-5-mini",
	created_at: "2026-11-19T08:00:00Z",
	articles: 9,
	unread: 0,
	audio_seconds: null,
};

function stream(digest: Digest): string {
	const half = Math.floor(digest.text.length / 2);
	const events: [string, unknown][] = [
		["delta", { text: digest.text.slice(0, half) }],
		["delta", { text: digest.text.slice(half) }],
		["done", { tokens_in: 2400, tokens_out: 300, cost: 0.002, digest }],
	];
	return events
		.map(([name, data]) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`)
		.join("");
}

/** The digests API with one past digest; records what the page sends. */
async function serve(page: Page) {
	await serveStatus(page, { time_zone: "Europe/Paris" }, [SOURCE]);
	const sent: { estimates: string[]; writes: unknown[]; marked: number } = {
		estimates: [],
		writes: [],
		marked: 0,
	};
	let digests: DigestRow[] = [OLDER];
	let digest = DIGEST;
	await page.route("/api/digests", async (route) => {
		if (route.request().method() === "GET")
			return route.fulfill({ json: digests });
		const { job: _, ...asked } = route.request().postDataJSON();
		sent.writes.push(asked);
		digests = [DIGEST, ...digests];
		await new Promise((r) => setTimeout(r, 300));
		return route.fulfill({
			contentType: "text/event-stream",
			body: stream(DIGEST),
		});
	});
	await page.route(
		(url) => url.pathname === "/api/digests/estimate",
		(route) => {
			sent.estimates.push(new URL(route.request().url()).search);
			return route.fulfill({ json: ESTIMATE });
		},
	);
	await page.route("/api/digests/5", (route) => {
		if (route.request().method() === "DELETE") {
			digests = digests.filter((row) => row.id !== 5);
			return route.fulfill({ status: 204 });
		}
		return route.fulfill({ json: digest });
	});
	await page.route("/api/digests/5/mark-read", (route) => {
		sent.marked += 1;
		digest = { ...digest, unread: 0 };
		return route.fulfill({ json: { ids: [11, 12] } });
	});
	await page.route("/api/digests/5/episodes/1/audio/estimate", (route) =>
		route.fulfill({ json: AUDIO_ESTIMATE }),
	);
	await page.route("/api/items/12", (route) =>
		route.fulfill({ json: article(12) }),
	);
	return sent;
}

function article(id: number): Item {
	return {
		id,
		title: "La COP fixe un nouvel objectif",
		url: `https://feedora.example.com/${id}`,
		author: null,
		published_at: "2026-11-20T07:00:00Z",
		first_seen_at: "2026-11-20T07:10:00Z",
		listed_at: "2026-11-20T07:00:00Z",
		sources: [
			{ id: 1, title: "Le Monde", comments_url: null, comments_site: null },
		],
		text: "Le texte de l'article.",
		content_from: "page",
		text_removed: false,
		page_blocked: null,
		has_feed_text: false,
		own_text: false,
		media: null,
		lang: "fr",
		expected_seconds: 60,
		read: false,
		starred: false,
		picked: false,
		feedback: null,
		summary: null,
		has_discussion: false,
		discussion_summary: null,
		translations: [],
		story: [],
		topics: [],
		highlights: [],
	};
}

test("the dialog says how many stories it covers, how, and what to do with the rest", async ({
	page,
}) => {
	await serve(page);
	await page.route(
		(url) => url.pathname === "/api/digests/estimate",
		(route) =>
			route.fulfill({
				json: { ...ESTIMATE, stories: 300, headlines: 174, left_out: 100 },
			}),
	);
	await page.goto("/digests");
	await page.getByRole("button", { name: "New digest" }).click();
	const form = page.getByRole("dialog", { name: "New digest" });
	// What is left out, on a line of its own: "174 in brief" and "100 not
	// covered" don't read as one count.
	await expect(form.getByRole("status").locator("span")).toHaveText([
		"Covers 200 of 300 stories (4 unread articles): 26 with a section, 174 in brief.",
		"Not covered: 100 stories. Mark this digest as read, then write another.",
	]);
});

test("a long digest's size is read out with the button that writes it", async ({
	page,
}) => {
	await serve(page);
	await page.route("/api/digests", (route) =>
		route.request().method() === "GET"
			? route.fulfill({ json: [] })
			: route.fulfill({
					contentType: "text/event-stream",
					body: 'event: confirm\ndata: {"tokens":85146,"cost":0.06}\n\n',
				}),
	);
	await page.goto("/digests");
	await page.getByRole("button", { name: "New digest" }).click();
	const form = page.getByRole("dialog", { name: "New digest" });
	await form.getByRole("button", { name: "Write digest" }).click();
	const write = form.getByRole("button", { name: "Write it" });
	await expect(write).toBeFocused();
	await expect(write).toHaveAccessibleDescription(/^This digest is long/);
});

test("a source's digest is written from Digests, read, marked read and deleted", async ({
	page,
}) => {
	const sent = await serve(page);
	await page.goto("/digests");
	await page.getByRole("button", { name: "New digest" }).click();
	const form = page.getByRole("dialog", { name: "New digest" });
	await form.getByRole("button", { name: /From/ }).click();
	await page.getByRole("option", { name: "Le Monde" }).click();
	await expect(form.getByRole("status")).toHaveText(
		"Covers 3 stories (4 unread articles).",
	);
	expect(sent.estimates.at(-1)).toBe("?view=source&id=1");
	// Below one cent, the estimate beside the button is exact still.
	const write = form.getByRole("button", { name: "Write digest" });
	await expect(write).toHaveAccessibleDescription("Estimated $0.0012");
	await expectAccessibleInBothSchemes(page, { screenshot: "digest-new" });

	await write.click();
	await expect(page).toHaveURL("/digests/5");
	expect(sent.writes).toEqual([{ view: "source", id: 1, confirmed: false }]);
	const digest = page.getByRole("article", { name: "Le Monde" });
	await expect(
		digest.getByRole("heading", { name: "Le budget adopté" }),
	).toBeVisible();
	await expectAccessibleInBothSchemes(page, { screenshot: "digest" });

	// Each story ends with the app's footer, whose link opens the article
	// in the app; the headlines only are listed apart.
	const climate = digest.getByRole("article", { name: "Le climat" });
	await expect(climate.getByRole("paragraph").last()).toContainText(
		/Le Monde.*\+2 more.*Read article ›/,
	);
	// Under the article's own title, the model's brief under it.
	const headlines = digest.getByRole("region", { name: "Headlines" });
	await expect(headlines.getByRole("listitem")).toHaveText(
		"Les marchés montentLa Bourse gagne 2 % après le vote.Le Monde",
	);
	await expect(headlines.getByRole("img", { name: "Unread" })).toHaveCount(1);
	await expect(digest.getByText("Autres titres")).toHaveCount(0);
	await climate.getByRole("link", { name: "Read article ›" }).click();
	await expect(page).toHaveURL("/item/12");
	await expect(
		page.getByRole("heading", { name: "La COP fixe un nouvel objectif" }),
	).toBeVisible();
	await page.goBack();

	// In the toolbar, and once at the end.
	const markRead = page.getByRole("button", {
		name: "Mark these 2 articles as read",
	});
	await expect(markRead).toHaveCount(2);
	await markRead.last().click();
	await expect(page.getByText("Marked 2 articles as read")).toBeVisible();
	// The pressed button is gone; the focus moves on to ⋯.
	const actions = page.getByRole("button", { name: "More actions" });
	await expect(actions).toBeFocused();
	expect(sent.marked).toBe(1);
	await expect(page.getByRole("button", { name: /Mark these/ })).toHaveCount(0);

	await actions.click();
	await page.getByRole("menuitem", { name: "Delete" }).click();
	const dialog = page.getByRole("alertdialog", { name: "Delete this digest?" });
	await expect(dialog).toHaveAccessibleDescription(
		"Its text is deleted. Its articles stay as they are.",
	);
	await dialog.getByRole("button", { name: "Delete" }).click();
	// Back to the digests, the source's pick spent.
	await expect(page).toHaveURL("/digests");
	const rows = page
		.getByRole("region", { name: "Digests" })
		.getByRole("link")
		// Not Picked articles, always first.
		.filter({ hasNotText: "Picked articles" });
	await expect(rows).toHaveCount(1);
	await expect(rows).toContainText("Stream (all sources)");
});

test("coming back from an article returns to the digest's place", async ({
	page,
}) => {
	await serve(page);
	// Short enough for the digest to scroll.
	const width = page.viewportSize()?.width ?? 1280;
	await page.setViewportSize({ width, height: 320 });
	await page.goto("/digests/5");
	const pane = page.getByRole("region", { name: "Digest", exact: true });
	const link = pane
		.getByRole("article", { name: "Le climat" })
		.getByRole("link", { name: "Read article ›" });
	await link.scrollIntoViewIfNeeded();
	const top = await pane.evaluate((element) => element.scrollTop);
	expect(top).toBeGreaterThan(0);
	await link.click();
	await expect(page).toHaveURL("/item/12");
	await page.goBack();
	await expect(link).toBeInViewport();
	expect(await pane.evaluate((element) => element.scrollTop)).toBe(top);
});

test("Back to the top shows in an open digest scrolled back up", async ({
	page,
}) => {
	await serve(page);
	// Long enough to be several screens long.
	await page.route("/api/digests/5", (route) =>
		route.fulfill({ json: { ...DIGEST, text: TEXT.repeat(20) } }),
	);
	await page.goto("/digests/5");
	const pane = page.getByRole("region", { name: "Digest", exact: true });
	const title = pane.getByRole("heading", { level: 2 });
	await expect(title).toBeVisible();
	const scroll = (heights: number) =>
		pane.evaluate(
			(element, to) =>
				new Promise<void>((done) => {
					element.addEventListener("scroll", () => done(), { once: true });
					element.scrollTo(0, Math.round(to * element.clientHeight));
				}),
			heights,
		);
	expect(
		await pane.evaluate((e) => e.scrollHeight / e.clientHeight),
	).toBeGreaterThan(3.5);
	const toTop = pane.getByRole("button", {
		name: "Back to the top",
		exact: true,
	});
	await scroll(3);
	await expect(toTop).toBeHidden();
	// Any scroll up past the first height shows it, far from the end too.
	await scroll(1.6);
	await toTop.click();
	await expect.poll(() => pane.evaluate((e) => e.scrollTop)).toBe(0);
	await expect(title).toBeFocused();
});

test("the digests are listed as rows, read ones grey, with their audio", async ({
	page,
}, { project }) => {
	await serve(page);
	await page.route("/api/digests", (route) =>
		route.fulfill({
			json: [
				{ ...DIGEST, unread: 2, audio_seconds: 420 },
				{ ...OLDER, unread: 0 },
			],
		}),
	);
	await page.goto("/digests");
	const digests = page.getByRole("region", { name: "Digests" });
	// Picked articles first, then the digests.
	await expect(digests.getByRole("link").first()).toHaveText(
		/^Picked articles/,
	);
	const rows = digests
		.getByRole("link")
		.filter({ hasNotText: "Picked articles" });
	await expect(rows).toHaveCount(2);
	// Unread articles left: the dot; the audio's length.
	await expect(rows.first().getByRole("img", { name: "Unread" })).toBeVisible();
	await expect(rows.first()).toContainText("7 min");
	await expect(rows.last().getByRole("img", { name: "Unread" })).toHaveCount(0);
	// No empty reader pane beside the list, nor on a phone.
	await expect(
		page.getByRole("region", { name: "Digest", exact: true }),
	).toBeHidden();
	await expect(page.getByText(/Select a digest/)).toHaveCount(0);
	await expectAccessibleInBothSchemes(page, { screenshot: "digests" });

	await rows.first().click();
	await expect(page).toHaveURL("/digests/5");
	// The list stays beside it, its row current; a phone shows the digest.
	if (project.name === "desktop")
		await expect(rows.first()).toHaveAttribute("aria-current", "page");
	await expect(page.getByRole("article", { name: "Le Monde" })).toBeVisible();

	// Another digest beside the list takes the open one's place: Back returns
	// to the list.
	if (project.name === "desktop") {
		await rows.last().click();
		await expect(page).toHaveURL(`/digests/${OLDER.id}`);
		await page.goBack();
		await expect(page).toHaveURL("/digests");
	}
});

test("New digest opens the dialog, which writes from the Stream", async ({
	page,
}) => {
	const sent = await serve(page);
	await page.goto("/digests");
	const digests = page.getByRole("region", { name: "Digests" });
	await digests.getByRole("button", { name: "New digest" }).click();
	const form = page.getByRole("dialog", { name: "New digest" });
	await expect(form.getByRole("status")).toHaveText(
		"Covers 3 stories (4 unread articles).",
	);
	await form.getByRole("button", { name: /Write digest/ }).click();
	await expect(page).toHaveURL("/digests/5");
	await expect(form).toHaveCount(0);
	expect(sent.writes).toEqual([{ view: "stream", id: null, confirmed: false }]);
});

test("From offers saved searches, topics and sources under their headings", async ({
	page,
}) => {
	const sent = await serve(page);
	await page.route("/api/saved-searches", (route) =>
		route.fulfill({
			json: [{ id: 4, name: "Budget", query: "budget", source_id: null }],
		}),
	);
	await page.route("/api/topics", (route) =>
		route.fulfill({ json: [{ id: 7, name: "Climat" }] }),
	);
	await page.goto("/digests");
	await page.getByRole("button", { name: "New digest" }).click();
	const form = page.getByRole("dialog", { name: "New digest" });
	await form.getByRole("button", { name: /From/ }).click();
	const listbox = page.getByRole("listbox");
	await expect(listbox.getByRole("option")).toHaveText([
		"Stream (all sources)",
		"Today",
		"Budget",
		"Climat",
		"Le Monde",
		"Pick articles…",
	]);
	await expect(
		listbox.getByRole("group", { name: "Saved searches" }),
	).toContainText("Budget");
	await expect(listbox.getByRole("group", { name: "Topics" })).toContainText(
		"Climat",
	);
	await expect(listbox.getByRole("group", { name: "Sources" })).toContainText(
		"Le Monde",
	);
	await page.getByRole("option", { name: "Climat" }).click();
	await expect(form.getByRole("status")).toHaveText(
		"Covers 3 stories (4 unread articles).",
	);
	expect(sent.estimates.at(-1)).toBe("?view=topic&id=7");
	await form.getByRole("button", { name: /Write digest/ }).click();
	await expect(page).toHaveURL("/digests/5");
	expect(sent.writes).toEqual([{ view: "topic", id: 7, confirmed: false }]);
});

test("From offers Picked while it holds articles, and writes from it", async ({
	page,
}) => {
	const sent = await serve(page);
	await page.route(isStatus, (route) =>
		route.fulfill({ json: status({ time_zone: "Europe/Paris", picked: 2 }) }),
	);
	await page.goto("/digests");
	await page.getByRole("button", { name: "New digest" }).click();
	const form = page.getByRole("dialog", { name: "New digest" });
	// It opens on Picked while articles are picked, whatever was chosen last.
	await expect(form.getByRole("button", { name: /From/ })).toContainText(
		"Picked (2)",
	);
	await form.getByRole("button", { name: /From/ }).click();
	const listbox = page.getByRole("listbox");
	await expect(listbox.getByRole("option")).toHaveText([
		"Stream (all sources)",
		"Today",
		"Picked (2)",
		"Le Monde",
		"Pick articles…",
	]);
	await page.getByRole("option", { name: "Picked (2)" }).click();
	await expect.poll(() => sent.estimates.at(-1)).toBe("?view=picked");
	// Picked takes read articles too: its count doesn't say unread.
	await expect(form.getByRole("status")).toHaveText(
		"Covers 3 stories (4 articles).",
	);
	await form.getByRole("button", { name: /Write digest/ }).click();
	await expect(page).toHaveURL("/digests/5");
	expect(sent.writes).toEqual([{ view: "picked", id: null, confirmed: false }]);
});

test("From offers Today after the Stream, and writes from it", async ({
	page,
}) => {
	const sent = await serve(page);
	await page.goto("/digests");
	await page.getByRole("button", { name: "New digest" }).click();
	const form = page.getByRole("dialog", { name: "New digest" });
	await form.getByRole("button", { name: /From/ }).click();
	await page.getByRole("option", { name: "Today" }).click();
	await expect.poll(() => sent.estimates.at(-1)).toBe("?view=today");
	await expect(form.getByRole("status")).toHaveText(
		"Covers 3 stories (4 unread articles).",
	);
	await form.getByRole("button", { name: /Write digest/ }).click();
	await expect(page).toHaveURL("/digests/5");
	expect(sent.writes).toEqual([{ view: "today", id: null, confirmed: false }]);
});

/** Answers the next digest write with its first piece, then waits for
    `moreDigest()` in the page to send the next one and `finishDigest()`
    to send the rest. */
async function holdWrite(page: Page) {
	const text = stream(DIGEST);
	const cut = text.indexOf("\n\n") + 2;
	const next = text.indexOf("\n\n", cut) + 2;
	await page.addInitScript(
		([first, more, rest]) => {
			const fetched = window.fetch;
			window.fetch = (input, init) => {
				const url = new URL(String(input), location.href);
				if (url.pathname !== "/api/digests" || init?.method !== "POST")
					return fetched(input, init);
				const encoder = new TextEncoder();
				let isMoreSent = false;
				const body = new ReadableStream({
					start(controller) {
						controller.enqueue(encoder.encode(first));
						Object.assign(window, {
							moreDigest: () => {
								isMoreSent = true;
								controller.enqueue(encoder.encode(more));
							},
							finishDigest: () => {
								controller.enqueue(encoder.encode(rest));
								controller.close();
							},
						});
					},
					// Asked for more once the page has read what was sent.
					pull() {
						if (isMoreSent) Object.assign(window, { isMoreRead: true });
					},
				});
				return Promise.resolve(
					new Response(body, {
						headers: { "content-type": "text/event-stream" },
					}),
				);
			};
		},
		[text.slice(0, cut), text.slice(cut, next), text.slice(next)],
	);
}

test("Write closes the dialog; the text streams into the reader pane", async ({
	page,
	isMobile,
}) => {
	await serve(page);
	await holdWrite(page);
	// On a phone, the list shows only without an open digest.
	await page.goto(isMobile ? "/digests" : "/digests/5");
	await page.getByRole("button", { name: "New digest" }).click();
	const form = page.getByRole("dialog", { name: "New digest" });
	await form.getByRole("button", { name: /Write digest/ }).click();
	await expect(form).toHaveCount(0);
	// The Writing… row, selected, in place of the digest that was open.
	await expect(page).toHaveURL("/digests");
	if (!isMobile) {
		const row = page
			.getByRole("region", { name: "Digests" })
			.getByRole("link", { name: /Writing…/ });
		await expect(row).toHaveAttribute("aria-current", "page");
		await expect(row).toContainText("Stream (all sources)");
	}
	const pane = page.getByRole("region", { name: "Digest", exact: true });
	await expect(
		pane.getByRole("heading", { name: "Stream (all sources)" }),
	).toBeVisible();
	await expect(pane.getByText("Une journée dominée")).toBeVisible();
	await expect(pane.getByRole("button", { name: "Stop" })).toBeVisible();
	await expectAccessibleInBothSchemes(page);

	await page.evaluate(() =>
		(window as unknown as { finishDigest: () => void }).finishDigest(),
	);
	await expect(page).toHaveURL("/digests/5");
	await expect(page.getByRole("article", { name: "Le Monde" })).toBeVisible();
	await expect(page.getByText("Writing…")).toHaveCount(0);
});

test("Stop ends the writing, which leaves nothing behind", async ({ page }) => {
	await serve(page);
	await holdWrite(page);
	// The server writes it: Stop asks it to stop.
	let stops = 0;
	await page.route("**/api/digests/writing*", (route) => {
		if (route.request().method() !== "DELETE") return route.fallback();
		expect(route.request().url()).toMatch(/\?job=.+/);
		stops += 1;
		return route.fulfill({ status: 204 });
	});
	await page.goto("/digests");
	await page.getByRole("button", { name: "New digest" }).click();
	await page
		.getByRole("dialog", { name: "New digest" })
		.getByRole("button", { name: /Write digest/ })
		.click();
	const pane = page.getByRole("region", { name: "Digest", exact: true });
	await pane.getByRole("button", { name: "Stop" }).click();
	await expect(page.getByText("Writing…")).toHaveCount(0);
	await expect.poll(() => stops).toBe(1);
	const digests = page.getByRole("region", { name: "Digests" });
	// The list again on a phone; the first digest has the focus, not
	// Picked articles above it.
	await expect(
		digests.getByRole("link").filter({ hasNotText: "Picked articles" }).first(),
	).toBeFocused();
	await expect(pane).toBeHidden();
	await expect(
		page.getByText("Digest stopped. Nothing was saved."),
	).toBeVisible();
});

test("a digest goes on writing while another view is open", async ({
	page,
	isMobile,
}) => {
	await serve(page);
	await holdWrite(page);
	await page.goto("/");
	const nav = page.getByRole("navigation", { name: "Sources and views" });
	if (isMobile)
		await page.getByRole("button", { name: "Show sidebar" }).click();
	await nav.getByRole("link", { name: /^Digests/ }).click();
	await page.getByRole("button", { name: "New digest" }).click();
	await page
		.getByRole("dialog", { name: "New digest" })
		.getByRole("button", { name: /Write digest/ })
		.click();
	const pane = page.getByRole("region", { name: "Digest", exact: true });
	await expect(pane.getByRole("button", { name: "Stop" })).toBeVisible();
	// Back to the Stream: Back on a phone, the sidebar beside the panes.
	if (isMobile) await page.goBack();
	else await nav.getByRole("link", { name: /^Stream/ }).click();
	// Exactly: the digest's "Stream (all sources)" heading is no sign of it.
	await expect(
		page.getByRole("heading", { name: "Stream", exact: true }),
	).toBeVisible();

	await page.evaluate(() =>
		(window as unknown as { finishDigest: () => void }).finishDigest(),
	);
	const toast = page
		.getByRole("alertdialog")
		.filter({ hasText: "Digest written" });
	await toast.getByRole("button", { name: "Open" }).click();
	await expect(page).toHaveURL("/digests/5");
	await expect(page.getByRole("article", { name: "Le Monde" })).toBeVisible();
	await expect(page.getByText("Writing…")).toHaveCount(0);
});

test("a digest being written is followed again after a reload", async ({
	page,
}) => {
	await serve(page);
	// Started before the reload: the server writes it, and says so until
	// it is stored.
	let joins = 0;
	await page.route(isStatus, (route) =>
		route.fulfill({
			json: status({
				time_zone: "Europe/Paris",
				writing_digest: joins
					? null
					: { view: "stream", id: null, job: "first" },
			}),
		}),
	);
	await page.route("/api/digests/writing*", (route) => {
		joins += 1;
		return route.fulfill({
			contentType: "text/event-stream",
			body: stream(DIGEST),
		});
	});
	await page.goto("/");
	const toast = page
		.getByRole("alertdialog")
		.filter({ hasText: "Digest written" });
	await toast.getByRole("button", { name: "Open" }).click();
	await expect(page).toHaveURL("/digests/5");
	await expect(page.getByRole("article", { name: "Le Monde" })).toBeVisible();
	expect(joins).toBe(1);
});

test("a digest whose connection is lost is followed until Feedora answers", async ({
	page,
}) => {
	await serve(page);
	// Its stream ends before it does, as a phone put to sleep loses it.
	const text = stream(DIGEST);
	await page.route("/api/digests", (route) =>
		route.request().method() === "POST"
			? route.fulfill({
					contentType: "text/event-stream",
					body: text.slice(0, text.indexOf("\n\n") + 2),
				})
			: route.fallback(),
	);
	// Back from the background, the network isn't there at first.
	let joins = 0;
	await page.route("/api/digests/writing*", (route) => {
		joins += 1;
		if (joins === 1) return route.abort("internetdisconnected");
		return route.fulfill({ contentType: "text/event-stream", body: text });
	});
	await page.goto("/digests");
	await page.getByRole("button", { name: "New digest" }).click();
	await page
		.getByRole("dialog", { name: "New digest" })
		.getByRole("button", { name: /Write digest/ })
		.click();
	await expect(page).toHaveURL("/digests/5");
	await expect(page.getByRole("article", { name: "Le Monde" })).toBeVisible();
	expect(joins).toBe(2);
	await expect(page.getByText("Feedora can't be reached")).toHaveCount(0);
});

test("a digest lost before its text starts closes the dialog once followed again", async ({
	page,
}) => {
	await serve(page);
	// The server writes it, though its connection was lost at once.
	let job = "";
	await page.route(isStatus, (route) =>
		route.fulfill({
			json: status({
				writing_digest: job ? { view: "stream", id: null, job } : null,
			}),
		}),
	);
	await page.route("/api/digests", (route) => {
		if (route.request().method() !== "POST") return route.fallback();
		job = route.request().postDataJSON().job;
		return route.abort();
	});
	// Followed again, and nothing written yet.
	let joins = 0;
	await page.route("/api/digests/writing*", () => {
		joins += 1;
	});
	await page.goto("/digests");
	await page.getByRole("button", { name: "New digest" }).click();
	const form = page.getByRole("dialog", { name: "New digest" });
	await form.getByRole("button", { name: /Write digest/ }).click();
	await expect.poll(() => joins).toBe(1);
	await expect(form).toHaveCount(0);
	await expect(page.getByRole("button", { name: "Stop" })).toBeVisible();
});

test("a digest that ended while its connection was lost gives way to one started since", async ({
	page,
}) => {
	await serve(page);
	const asked: string[] = [];
	await page.route("/api/digests/writing*", (route) => {
		const request = route.request();
		asked.push(
			`${request.method()} ${new URL(request.url()).searchParams.get("job")}`,
		);
		// Ended, and another was started.
		return route.fulfill({
			status: 409,
			contentType: "application/problem+json",
			json: { code: "digest_writing", detail: "Another digest." },
		});
	});
	const text = stream(DIGEST);
	let job = "";
	await page.route("/api/digests", (route) => {
		if (route.request().method() !== "POST") return route.fallback();
		job = route.request().postDataJSON().job;
		return route.fulfill({
			contentType: "text/event-stream",
			body: text.slice(0, text.indexOf("\n\n") + 2),
		});
	});
	await page.goto("/digests");
	await page.getByRole("button", { name: "New digest" }).click();
	await page
		.getByRole("dialog", { name: "New digest" })
		.getByRole("button", { name: /Write digest/ })
		.click();
	await expect.poll(() => asked).toEqual([`GET ${job}`]);
	expect(job).not.toBe("");
	await expect(page.getByText("Nothing was saved")).toHaveCount(0);
	await expect(page.getByRole("button", { name: "Stop" })).toHaveCount(0);
});

test("a digest gone with a restart says so", async ({ page }) => {
	await serve(page);
	await page.route(isStatus, (route) =>
		route.fulfill({
			json: status({
				time_zone: "Europe/Paris",
				writing_digest: { view: "stream", id: null, job: "first" },
			}),
		}),
	);
	// The status asked before the restart; the job went with it.
	await page.goto("/");
	await expect(
		page.getByText(
			"The digest stopped when Feedora restarted. Nothing was saved.",
		),
	).toBeVisible();
});

test("a digest being written has Back or Focus; Back shows the list", async ({
	page,
	isMobile,
}) => {
	await serve(page);
	await holdWrite(page);
	await page.goto("/digests");
	await page.getByRole("button", { name: "New digest" }).click();
	await page
		.getByRole("dialog", { name: "New digest" })
		.getByRole("button", { name: /Write digest/ })
		.click();
	const pane = page.getByRole("region", { name: "Digest", exact: true });
	const bar = pane.getByRole("toolbar", { name: "Article actions" });
	await expect(bar.getByRole("button", { name: "Stop" })).toBeVisible();
	if (!isMobile) {
		await bar.getByRole("button", { name: "Focus" }).click();
		await expect(page.getByRole("region", { name: "Digests" })).toBeHidden();
		await page.keyboard.press("Escape");
		await expect(page.getByRole("region", { name: "Digests" })).toBeVisible();
		return;
	}
	// The list, with its Writing… row, while the digest is written.
	await bar.getByRole("button", { name: "All digests" }).click();
	const row = page
		.getByRole("region", { name: "Digests" })
		.getByRole("link", { name: /Writing…/ });
	await expect(row).toBeVisible();
	await expect(pane.getByRole("button", { name: "Stop" })).toBeHidden();
	// More text keeps the list.
	await page.evaluate(() =>
		(window as unknown as { moreDigest: () => void }).moreDigest(),
	);
	await page.waitForFunction(
		() => (window as unknown as { isMoreRead: boolean }).isMoreRead,
	);
	// The text is shown at the next frame.
	await page.evaluate(
		() => new Promise((done) => requestAnimationFrame(() => setTimeout(done))),
	);
	await expect(row).toBeVisible();
	await expect(pane.getByRole("button", { name: "Stop" })).toBeHidden();
	// Its row shows it again.
	await row.click();
	await expect(pane.getByRole("button", { name: "Stop" })).toBeVisible();
	await bar.getByRole("button", { name: "All digests" }).click();
	await page.evaluate(() =>
		(window as unknown as { finishDigest: () => void }).finishDigest(),
	);
	await expect(page).toHaveURL("/digests/5");
	await expect(page.getByRole("article", { name: "Le Monde" })).toBeVisible();
});

test("the toolbar's Mark these as read gives the focus to ⋯", async ({
	page,
}) => {
	const sent = await serve(page);
	await page.goto("/digests/5");
	const toolbar = page.getByRole("toolbar", { name: "Article actions" });
	await toolbar
		.getByRole("button", { name: "Mark these 2 articles as read" })
		.click();
	await expect(page.getByText("Marked 2 articles as read")).toBeVisible();
	expect(sent.marked).toBe(1);
	await expect(page.getByRole("button", { name: /Mark these/ })).toHaveCount(0);
	await expect(
		toolbar.getByRole("button", { name: "More actions" }),
	).toBeFocused();
});

test("a themed digest shows each theme's stories under its name, then the rest", async ({
	page,
}) => {
	await serve(page);
	const themed: Digest = {
		...DIGEST,
		text: `${TEXT}\n- Les taux baissent. [·](feedora:item/14)`,
		items: [11, 12, 13, 14],
		stories: [...DIGEST.stories, story(14, "Les taux baissent")],
		themes: [
			{ number: 1, name: "Budget de l'État", items: [11, 13] },
			{ number: 2, name: "Climat", items: [12] },
		],
	};
	const marked: string[] = [];
	await page.route("/api/digests/5", (route) =>
		route.fulfill({ json: themed }),
	);
	await page.route(
		(url) => url.pathname === "/api/digests/5/mark-read",
		(route) => {
			marked.push(new URL(route.request().url()).search);
			themed.stories = themed.stories.map((row) =>
				row.id === 13 ? { ...row, read: true } : row,
			);
			return route.fulfill({ json: { ids: [13] } });
		},
	);
	await page.goto("/digests/5");
	// One AI card holds the opening, the app's line under it and the audio;
	// the themes' cards follow it. The model shows only with Show the model.
	const ai = page.getByRole("region", { name: "AI digest" });
	await expect(ai).toContainText(/\d+ articles?/);
	await expect(ai).not.toContainText("gpt-5-mini");
	await page.evaluate(() => localStorage.setItem("feedora.model.shown", "1"));
	await page.reload();
	await expect(ai).toContainText("gpt-5-mini · Change model");
	await expect(ai).toContainText(
		"Une journée dominée par la politique budgétaire.",
	);
	await expect(ai.getByRole("article")).toHaveCount(0);
	const budget = page.getByRole("region", { name: "Budget de l'État" });
	await expect(budget.getByRole("article")).toHaveCount(1);
	// Each theme's count of stories beside its name, Other stories' too.
	await expect(budget.getByText("2 stories", { exact: true })).toBeVisible();
	await expect(
		page.getByRole("region", { name: "Climat" }).getByText("1 story"),
	).toBeVisible();
	await expect(
		page.getByRole("region", { name: "Other stories" }).getByText("1 story"),
	).toBeVisible();
	await expect(
		budget.getByRole("link", { name: "Les marchés montent" }),
	).toBeVisible();
	await expect(
		page.getByRole("region", { name: "Climat" }).getByRole("article"),
	).toHaveAccessibleName("Le climat");
	await expect(
		page
			.getByRole("region", { name: "Other stories" })
			.getByRole("link", { name: "Les taux baissent" }),
	).toBeVisible();
	await expectAccessibleInBothSchemes(page);

	// One button marks a theme read, and goes with its unread stories; the
	// focus goes to the theme's name. Other stories has none.
	await expect(
		page.getByRole("region", { name: "Other stories" }).getByRole("button"),
	).toHaveCount(0);
	await expect(budget.getByRole("button", { name: /^More/ })).toHaveCount(0);
	await budget
		.getByRole("button", { name: "Mark Budget de l'État as read" })
		.click();
	await expect(page.getByText("Marked 1 article as read")).toBeVisible();
	expect(marked).toEqual(["?theme=1"]);
	await expect(budget.getByRole("button", { name: /as read$/ })).toHaveCount(0);
	await expect(
		budget.getByRole("heading", { name: "Budget de l'État" }),
	).toBeFocused();
	await expect(
		page
			.getByRole("region", { name: "Climat" })
			.getByRole("button", { name: "Mark Climat as read" }),
	).toBeVisible();
});

test("a theme's long name wraps beside its whole count", async ({ page }) => {
	await page.setViewportSize({ width: 360, height: 740 });
	await serve(page);
	const name = "Budget de l'État et politique budgétaire européenne";
	await page.route("/api/digests/5", (route) =>
		route.fulfill({
			json: { ...DIGEST, themes: [{ number: 1, name, items: [11, 13] }] },
		}),
	);
	await page.goto("/digests/5");
	const theme = page.getByRole("region", { name });
	const count = theme.getByText("2 stories", { exact: true });
	await expect(count).toBeVisible();
	for (const text of [
		count.locator(".."),
		theme.getByRole("heading", { name }),
	])
		expect(
			await text.evaluate((box) => box.scrollWidth - box.clientWidth),
		).toBeLessThanOrEqual(0);
	await expectHeadingsInOrder(page);
});

test("a source named by one long word wraps in a digest", async ({ page }) => {
	await page.setViewportSize({ width: 412, height: 860 });
	await serve(page);
	const title = "feedora.example.com/".repeat(12);
	await page.route("/api/digests/5", (route) =>
		route.fulfill({
			json: {
				...DIGEST,
				stories: DIGEST.stories.map((item) => ({
					...item,
					sources: [{ id: 1, title }],
				})),
			},
		}),
	);
	await page.goto("/digests/5");
	const name = page.getByText(title).first();
	await expect(name).toBeVisible();
	const box = await name.boundingBox();
	expect((box?.x ?? 0) + (box?.width ?? 0)).toBeLessThanOrEqual(412);
});

test("an open digest's bar is laid out as the reader's", async ({ page }) => {
	await serve(page);
	await page.goto("/digests/5");
	const pane = page.getByRole("region", { name: "Digest", exact: true });
	const bar = pane.getByRole("toolbar", { name: "Article actions" });
	// Back first, where the reader has it, at every width; ⋯ last, both
	// 8 px from the bar's edges.
	const first = bar.getByRole("button", { name: "All digests" });
	const last = bar.getByRole("button", { name: "More actions" });
	await expect(first).toBeVisible();
	const [b, f, l] = await Promise.all(
		[bar, first, last].map((locator) => locator.boundingBox()),
	);
	if (!b || !f || !l) throw new Error("not laid out");
	expect(f.x - b.x).toBe(8);
	expect(b.x + b.width - (l.x + l.width)).toBe(8);
	expect(b.height).toBe(52);
	// The title area counts the digest's unread articles, then Mark these
	// as read and Listen, in the reader's order of state then AI.
	await expect(bar.getByText("2 left", { exact: true })).toBeVisible();
	const mark = bar.getByRole("button", {
		name: "Mark these 2 articles as read",
	});
	const listen = bar.getByRole("button", { name: "Listen" });
	const [m, n] = await Promise.all([mark.boundingBox(), listen.boundingBox()]);
	if (!m || !n) throw new Error("not laid out");
	expect(m.x).toBeLessThan(n.x);
	expect(n.x).toBeLessThan(l.x);
	await mark.click();
	await expect(bar.getByText("All read", { exact: true })).toBeVisible();
});

test("an open digest's bar shows its title once it scrolls away", async ({
	page,
}) => {
	await serve(page);
	await page.route("/api/digests/5", (route) =>
		route.fulfill({ json: { ...DIGEST, text: TEXT.repeat(8) } }),
	);
	await page.goto("/digests/5");
	const pane = page.getByRole("region", { name: "Digest", exact: true });
	const toTop = pane
		.getByRole("toolbar", { name: "Article actions" })
		.getByRole("button", { name: "Le Monde, back to the top" });
	await expect(pane.getByRole("heading", { level: 2 })).toBeVisible();
	await expect(toTop).toBeHidden();
	await pane.evaluate((element) => element.scrollTo(0, 400));
	await expect(toTop).toBeVisible();
	await toTop.click();
	await expect.poll(() => pane.evaluate((e) => e.scrollTop)).toBe(0);
	await expect(toTop).toBeHidden();
});

test("Focus shows an open digest alone", async ({ page, isMobile }) => {
	test.skip(isMobile, "the phone shows one pane at a time");
	await page.setViewportSize({ width: 1280, height: 800 });
	await serve(page);
	await page.goto("/digests/5");
	const list = page.getByRole("region", { name: "Digests" });
	const pane = page.getByRole("region", { name: "Digest", exact: true });
	const nav = page.getByRole("navigation", { name: "Sources and views" });
	await expect(list).toBeVisible();
	await pane.getByRole("button", { name: "Focus" }).click();
	await expect(list).toBeHidden();
	await expect(nav).toBeHidden();
	await expect.poll(async () => (await pane.boundingBox())?.width).toBe(1280);
	await page.keyboard.press("Escape");
	await expect(list).toBeVisible();
	await expect(pane.getByRole("button", { name: "Focus" })).toBeFocused();
	// With no digest open, the list always shows.
	await page.keyboard.press("f");
	await expect(list).toBeHidden();
	await page.goto("/digests");
	await expect(list).toBeVisible();
});

test("Digests follow the layout: Back, Esc and the row just read", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, "the phone shows one pane at a time");
	await page.setViewportSize({ width: 1280, height: 800 });
	await serve(page);
	await page.route("/api/digests", (route) =>
		route.fulfill({ json: [DIGEST] }),
	);
	await page.goto("/digests");
	const list = page.getByRole("region", { name: "Digests" });
	const pane = page.getByRole("region", { name: "Digest", exact: true });
	const row = list.getByRole("link", { name: /Le Monde/ });
	// Side by side: the digest opens beside the list, Esc closes it.
	await row.click();
	await expect(pane).toBeVisible();
	await expect(list).toBeVisible();
	await expect(
		pane.getByRole("toolbar").getByRole("button").first(),
	).toHaveAccessibleName("All digests");
	// The focus in the reader, as after reading: on the digest's title,
	// which a click on the article's top would hit under the bar once the
	// digest is taller than the pane.
	await pane.getByRole("heading", { name: "Le Monde", level: 2 }).click();
	await page.keyboard.press("Escape");
	await expect(page).toHaveURL("/digests");
	await expect(pane).toBeHidden();
	await expect(row).toBeFocused();

	// Without room for both, the digest takes the list's place, with Back.
	await page.setViewportSize({ width: 1000, height: 800 });
	await row.click();
	await expect(pane).toBeVisible();
	await expect(list).toBeHidden();
	await pane.getByRole("button", { name: "All digests" }).click();
	await expect(page).toHaveURL("/digests");
	await expect(list).toBeVisible();
	await expect(pane).toBeHidden();
	await expect(row).toBeFocused();
});

test("a remembered source that no longer exists falls back to the Stream", async ({
	page,
}) => {
	const sent = await serve(page);
	await page.addInitScript(() =>
		localStorage.setItem(
			"feedora.digest.form",
			JSON.stringify({ view: "source", id: 99 }),
		),
	);
	await page.goto("/digests");
	await page.getByRole("button", { name: "New digest" }).click();
	const form = page.getByRole("dialog", { name: "New digest" });
	await expect(form.getByRole("button", { name: /From/ })).toContainText(
		"Stream (all sources)",
	);
	await expect(form.getByRole("status")).toHaveText(
		"Covers 3 stories (4 unread articles).",
	);
	expect(sent.estimates.at(-1)).toBe("?view=stream");
});

const AUDIO_ESTIMATE: AudioEstimate = { seconds: 700, cost: 0.034 };

const SCRIPT = `Bonjour, voici votre synthèse du jour.

Le Parlement a voté le budget mardi soir.`;

const MADE: Episode = {
	number: 1,
	kind: "whole",
	theme: null,
	status: "ready",
	progress: null,
	error: null,
	script: SCRIPT,
	file: true,
	seconds: 690,
	created_at: "2026-11-20T09:00:00Z",
};

/** Digest 5 whose audio goes through `states` (each read moves on to the
    next) once started; records the starts and cancels. */
async function serveAudio(
	page: Page,
	first: Episode,
	states: Episode[],
	start: { status: number; contentType: string; body: string } | null = null,
) {
	await serveStatus(page, { time_zone: "Europe/Paris" }, [SOURCE]);
	const sent = { starts: 0, cancels: 0 };
	let audio = first;
	let next = 0;
	await page.route("/api/digests/5", (route) => {
		if (audio.status === "making" && next < states.length)
			audio = states[next++] ?? audio;
		return route.fulfill({ json: { ...DIGEST, episodes: [audio] } });
	});
	await page.route("/api/digests/5/episodes/1/audio/estimate", (route) =>
		route.fulfill({ json: AUDIO_ESTIMATE }),
	);
	await page.route("/api/digests/5/episodes/1/audio", (route) => {
		// The file itself, at the same address, is not a start.
		if (route.request().method() !== "POST") return route.fallback();
		sent.starts += 1;
		if (start) return route.fulfill(start);
		// The script stays, to be spoken again.
		audio = {
			...NO_AUDIO,
			script: audio.script,
			status: "making",
			progress: 0,
		};
		return route.fulfill({ status: 202, json: audio });
	});
	await page.route("/api/digests/5/episodes/1/audio/cancel", (route) => {
		sent.cancels += 1;
		audio = { ...audio, status: "cancelled", progress: null };
		return route.fulfill({ status: 204 });
	});
	return sent;
}

test("an audio digest is made, with its progress, a toast and the transcript", async ({
	page,
}) => {
	const making = { ...NO_AUDIO, status: "making", progress: 0.5 } as const;
	const sent = await serveAudio(page, NO_AUDIO, [making, MADE]);
	await page.goto("/digests/5");
	const audio = page.getByRole("region", { name: "Audio digest" });
	// One row: the digest's name, its estimate under it and Create.
	const create = audio.getByRole("button", { name: "Create", exact: true });
	await expect(create).toHaveAccessibleDescription("Estimated 12 min, $0.03");
	await expectAccessibleInBothSchemes(page, {
		screenshot: "digest-audio-offer",
	});
	await create.click();
	const progress = audio.getByRole("progressbar", {
		name: "Making the audio digest…",
	});
	await expect(progress).toHaveJSProperty("value", 0.5);
	// The pressed button is gone: the focus is on Cancel.
	await expect(audio.getByRole("button", { name: "Cancel" })).toBeFocused();
	await expectAccessibleInBothSchemes(page, { screenshot: "digest-audio" });

	const toast = page.getByRole("alertdialog").filter({
		hasText: "Audio digest ready",
	});
	await expect(toast).toBeVisible();
	await expect(progress).toHaveCount(0);
	// Cancel is gone too: the focus is on Play.
	await expect(audio.getByRole("button", { name: /^Play/ })).toBeFocused();
	await expect(audio.getByText("12 min", { exact: true })).toBeVisible();
	await expect(audio.getByRole("button", { name: /Create/ })).toHaveCount(0);
	await audio.getByRole("button", { name: /^Transcript of / }).click();
	await expect(audio.getByText("Le Parlement a voté")).toBeVisible();
	expect(sent.starts).toBe(1);
});

test("a cancelled audio digest can be made again", async ({ page }) => {
	const making = { ...NO_AUDIO, status: "making", progress: 0 } as const;
	const sent = await serveAudio(page, making, []);
	await page.goto("/digests/5");
	const audio = page.getByRole("region", { name: "Audio digest" });
	await audio.getByRole("button", { name: "Cancel" }).click();
	await expect(audio.getByText("Audio digest cancelled.")).toBeVisible();
	await expect(
		audio.getByRole("button", { name: "Create", exact: true }),
	).toBeFocused();
	expect(sent.cancels).toBe(1);
});

test("a pruned audio digest keeps its transcript, with Re-create audio", async ({
	page,
}) => {
	await serveAudio(page, { ...MADE, file: false }, []);
	await page.goto("/digests/5");
	const audio = page.getByRole("region", { name: "Audio digest" });
	await expect(audio.getByText(/Its audio file was deleted/)).toBeVisible();
	await expect(
		audio.getByRole("button", { name: "Re-create audio" }),
	).toBeVisible();
	await audio.getByRole("button", { name: /^Transcript of / }).click();
	await expect(audio.getByText("Le Parlement a voté")).toBeVisible();
	await expectAccessibleInBothSchemes(page, { screenshot: "digest-pruned" });
	// Made again, it keeps showing the transcript it speaks.
	await audio.getByRole("button", { name: /Re-create audio/ }).click();
	await expect(
		audio.getByRole("progressbar", { name: "Making the audio digest…" }),
	).toBeVisible();
	await expect(audio.getByText("Le Parlement a voté")).toBeVisible();
});

test("a failed first audio keeps its transcript and offers Create again", async ({
	page,
}) => {
	await serveAudio(
		page,
		{
			...NO_AUDIO,
			status: "failed",
			error: { code: "ai_unreachable", detail: "Down.", said: null },
			script: SCRIPT,
		},
		[],
	);
	await page.goto("/digests/5");
	const audio = page.getByRole("region", { name: "Audio digest" });
	await expect(
		audio.getByRole("button", { name: "Create", exact: true }),
	).toBeVisible();
	await audio.getByRole("button", { name: /^Transcript of / }).click();
	await expect(audio.getByText("Le Parlement a voté")).toBeVisible();
});

test("an audio digest that can't start or failed says why, with a link", async ({
	page,
}) => {
	const failed: Episode = {
		...NO_AUDIO,
		status: "failed",
		error: { code: "ai_bad_key", detail: "Bad key", said: null },
	};
	await serveAudio(page, failed, [], {
		status: 409,
		contentType: "application/problem+json",
		body: JSON.stringify({
			code: "speech_no_voice",
			detail: "Choose a voice for Speech first.",
		}),
	});
	await page.goto("/digests/5");
	const audio = page.getByRole("region", { name: "Audio digest" });
	await expect(
		audio.getByText(/refused the API key/).getByRole("link"),
	).toHaveText("AI providers");
	await audio.getByRole("button", { name: "Create", exact: true }).click();
	await expect(
		page.getByRole("alertdialog").filter({
			hasText: "Choose a voice for Speech first.",
		}),
	).toBeVisible();
});

test("without a voice, the audio digest offers the setup link, not a button", async ({
	page,
}) => {
	const sent = await serveAudio(page, NO_AUDIO, []);
	await page.route("/api/digests/5/episodes/1/audio/estimate", (route) =>
		route.fulfill({
			status: 409,
			contentType: "application/problem+json",
			body: JSON.stringify({
				code: "speech_no_voice",
				detail: "Choose a voice for Speech first.",
			}),
		}),
	);
	await page.goto("/digests/5");
	const audio = page.getByRole("region", { name: "Audio digest" });
	await expect(
		audio.getByText("Choose a voice for Speech first.").getByRole("link"),
	).toHaveText("AI models");
	await expect(audio.getByRole("button", { name: /Create/ })).toHaveCount(0);
	expect(sent.starts).toBe(0);
});

test("a themed digest's episodes are one row each, created one by one or all at once", async ({
	page,
}) => {
	await serve(page);
	const themed: Digest = {
		...DIGEST,
		themes: [{ number: 1, name: "Budget", items: [11] }],
		episodes: [
			{ ...NO_AUDIO, number: 1, kind: "overview" },
			{ ...NO_AUDIO, number: 2, kind: "theme", theme: 1 },
			{ ...NO_AUDIO, number: 3, kind: "other" },
		],
	};
	await page.route("/api/digests/5", (route) =>
		route.fulfill({ json: themed }),
	);
	await page.route("/api/digests/5/audio/estimate", (route) =>
		route.fulfill({ json: { seconds: 540, cost: 0.042 } }),
	);
	await page.route(
		/\/api\/digests\/5\/episodes\/\d\/audio\/estimate$/,
		(route) => route.fulfill({ json: { seconds: 180, cost: 0.014 } }),
	);
	await page.route("/api/digests/5/audio", (route) =>
		route.fulfill({
			status: 202,
			json: themed.episodes.map((episode) => ({
				...episode,
				status: "queued",
				progress: 0,
			})),
		}),
	);
	await page.goto("/digests/5");
	const card = page.getByRole("region", { name: "Audio digest" });
	// One row per episode, its estimate under its name, Create at its end;
	// then Create all with the total.
	await expect(card.getByRole("listitem")).toHaveCount(4);
	for (const name of ["Overview", "Budget", "Other stories"]) {
		await expect(
			card.getByRole("button", { name: `Create ${name}`, exact: true }),
		).toBeVisible();
	}
	await expect(card.getByText("Estimated 3 min, $0.01")).toHaveCount(3);
	await expect(card.getByText("Estimated 9 min, $0.04")).toBeVisible();
	for (const name of ["Overview", "Budget", "Other stories"]) {
		await expect(card.getByText(name, { exact: true })).toBeVisible();
	}
	await expectAccessibleInBothSchemes(page);

	await card.getByRole("button", { name: "Create all" }).click();
	await expect(card.getByText("Waiting to be made…")).toHaveCount(3);
	await expect(card.getByRole("button", { name: "Create all" })).toHaveCount(0);
	await expect(card.getByRole("button", { name: "Cancel" })).toHaveCount(3);
});

test("Create all's total follows the episodes left to make", async ({
	page,
}) => {
	await serve(page);
	const themed: Digest = {
		...DIGEST,
		episodes: [
			{ ...NO_AUDIO, number: 1, kind: "overview" },
			{ ...NO_AUDIO, number: 2, kind: "other" },
		],
	};
	const [first] = themed.episodes;
	if (!first) throw new Error("no episode");
	await page.route("/api/digests/5", (route) => {
		if (first.status === "making") Object.assign(first, MADE, { number: 1 });
		return route.fulfill({ json: themed });
	});
	await page.route("/api/digests/5/audio/estimate", (route) =>
		route.fulfill({
			json: { seconds: first.status === null ? 780 : 540, cost: null },
		}),
	);
	await page.route(
		/\/api\/digests\/5\/episodes\/\d\/audio\/estimate$/,
		(route) => route.fulfill({ json: { seconds: 180, cost: null } }),
	);
	await page.route("/api/digests/5/episodes/1/audio", (route) => {
		Object.assign(first, { status: "making", progress: 0 });
		return route.fulfill({ status: 202, json: first });
	});
	await page.goto("/digests/5");
	const card = page.getByRole("region", { name: "Audio digest" });
	const all = card.getByRole("button", { name: "Create all" });
	await expect(all).toHaveAccessibleDescription("Estimated 13 min");
	await card
		.getByRole("button", { name: /^Create (?!all)/ })
		.first()
		.click();
	await expect(card.getByRole("button", { name: "Play all" })).toBeVisible();
	await expect(all).toHaveAccessibleDescription("Estimated 9 min");
});
