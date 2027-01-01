// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import type { Chat, ChatMessage, Item, ItemRow } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { goOffline, goOnline } from "./offline";
import { DEFAULT_SETTINGS, serveStatus } from "./status";

const ITEM: Item = {
	id: 1,
	title: "Le noyau Linux 6.18 améliore la gestion de l'énergie",
	url: "https://feedora.example.com/1",
	author: null,
	published_at: "2026-11-03T09:30:00Z",
	first_seen_at: "2026-11-03T09:45:00Z",
	listed_at: "2026-11-03T09:30:00Z",
	sources: [
		{ id: 1, title: "Le Monde", comments_url: null, comments_site: null },
	],
	text: "Le noyau consomme moins d'énergie en veille.",
	content_from: "page",
	text_removed: false,
	page_blocked: null,
	has_feed_text: false,
	own_text: false,
	media: null,
	lang: "fr",
	expected_seconds: 100,
	read: true,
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

function message(role: ChatMessage["role"], content: string): ChatMessage {
	return { role, content, status: "done", created_at: "2026-11-11T10:00:00Z" };
}

/** An answer streamed in two chunks, then `done`. */
function answer(text: string, index = 1): string {
	const half = Math.floor(text.length / 2);
	const events: [string, unknown][] = [
		["delta", { text: text.slice(0, half) }],
		["delta", { text: text.slice(half) }],
		[
			"done",
			{
				index,
				tokens_in: 100,
				tokens_out: 20,
				cost: null,
				message: message("assistant", text),
			},
		],
	];
	return events
		.map(([name, data]) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`)
		.join("");
}

type Answer = { body: string; delay?: number };

/** Serves the article and its conversation `chat`, then the `others` in the
    list after it, answering each question with the next of `answers`;
    records the requests. */
async function serve(
	page: Page,
	chat: Chat,
	answers: Answer[] = [],
	others: Item[] = [],
) {
	const rows: ItemRow[] = [ITEM, ...others].map((item) => ({
		id: item.id,
		title: item.title,
		url: item.url,
		sources: [{ id: 1, title: "Le Monde" }],
		published_at: null,
		first_seen_at: new Date().toISOString(),
		listed_at: new Date().toISOString(),
		read: true,
		starred: false,
		picked: false,
		label: null,
		story_others: 0,
		picture: null,
	}));
	await serveStatus(page, { time_zone: "Europe/Paris" }, [], {
		items: rows,
		next_cursor: null,
		newest: "newest-1",
	});
	await page.route("/api/settings", (route) =>
		route.fulfill({
			json: {
				...DEFAULT_SETTINGS,
				ai_output_language: { tag: "fr", name: "French" },
			},
		}),
	);
	for (const item of [ITEM, ...others])
		await page.route(`/api/items/${item.id}`, (route) =>
			route.fulfill({ json: item }),
		);
	const sent: unknown[] = [];
	let reads = 0;
	let clears = 0;
	await page.route("/api/items/1/chat", async (route) => {
		if (route.request().method() === "GET") {
			reads += 1;
			return route.fulfill({ json: chat });
		}
		if (route.request().method() === "DELETE") {
			clears += 1;
			// The first one fails, slowly.
			if (clears === 1) {
				await new Promise((r) => setTimeout(r, 300));
				return route.fulfill({
					status: 500,
					contentType: "application/problem+json",
					json: { code: "internal_error", detail: "Internal error" },
				});
			}
			return route.fulfill({ status: 204 });
		}
		sent.push(route.request().postDataJSON());
		const next = answers[Math.min(sent.length, answers.length) - 1];
		if (!next) throw new Error("No answer");
		if (next.delay) await new Promise((r) => setTimeout(r, next.delay));
		return route
			.fulfill({ contentType: "text/event-stream", body: next.body })
			.catch(() => {
				// Stopped: the page left the request.
			});
	});
	return { sent, reads: () => reads, clears: () => clears };
}

function reader(page: Page) {
	return page.getByRole("region", { name: "Article", exact: true });
}

function chatButton(page: Page) {
	return page
		.getByRole("toolbar", { name: "Article actions" })
		.getByRole("button", { name: "Chat" });
}

test("Chat opens a drawer where a question streams its answer", async ({
	page,
}) => {
	const { sent } = await serve(page, { messages: [], text_changed: false }, [
		{ body: answer("Il consomme **moins** en veille.") },
	]);
	await page.goto("/item/1");
	await expect(reader(page).getByText(/consomme moins/)).toBeVisible();
	await chatButton(page).click();
	const drawer = page.getByRole("dialog", { name: "Chat" });
	await expect(drawer).toBeVisible();
	const question = drawer.getByRole("textbox", { name: "Question" });
	await expect(question).toBeFocused();

	await question.fill("Que change cette version ?");
	await question.press("Enter");
	await expect(drawer.getByText("Que change cette version ?")).toBeVisible();
	const reply = drawer
		.locator('[lang="fr"]')
		.filter({ hasText: "Il consomme" });
	await expect(reply.locator("strong")).toHaveText("moins");
	await expect(question).toHaveValue("");
	expect(sent).toEqual([
		{ action: "ask", question: "Que change cette version ?" },
	]);
	await expectAccessibleInBothSchemes(page, { screenshot: "chat" });

	await question.press("Escape");
	await expect(drawer).toBeHidden();
	await expect(chatButton(page)).toBeFocused();
});

test("a saved conversation shows, noting a text that changed since", async ({
	page,
}) => {
	await serve(
		page,
		{
			messages: [
				message("user", "Quoi de neuf ?"),
				{ ...message("assistant", "Un nouveau pilote."), model: "gpt-5-mini" },
			],
			text_changed: true,
		},
		[],
		[{ ...ITEM, id: 2, title: "Second", text: "Second article text." }],
	);
	// Show the model, chosen in Settings > AI models.
	await page.addInitScript(() =>
		localStorage.setItem("feedora.model.shown", "1"),
	);
	await page.goto("/item/1");
	await chatButton(page).click();
	const drawer = page.getByRole("dialog", { name: "Chat" });
	await expect(drawer.getByText("Quoi de neuf ?")).toBeVisible();
	await expect(drawer.getByText("Un nouveau pilote.")).toBeVisible();
	await expect(drawer).toContainText(
		"The article's text changed since this conversation started.",
	);
	// The model of the last answer, one tap from its setting; Back returns.
	await expect(drawer).toContainText("gpt-5-mini · Change model");
	await drawer.getByRole("link", { name: "Change model" }).click();
	await expect(page).toHaveURL(/\/settings#models$/);
	// The models are a group of the AI section.
	await expect(
		page.getByRole("heading", { name: "AI", exact: true, level: 2 }),
	).toBeVisible();
	// Back returns to the chat, open again with its conversation.
	await page.goBack();
	await expect(page).toHaveURL(/\/item\/1$/);
	await expect(drawer.getByText("Un nouveau pilote.")).toBeVisible();
	// It took its entry back: closing it goes back over that entry, to the
	// article under it.
	await page.keyboard.press("Escape");
	await expect(drawer).toBeHidden();
	await expect(page).toHaveURL(/\/item\/1$/);
	await expect(reader(page).getByText(/consomme moins/)).toBeVisible();
	expect(await page.evaluate(() => history.state?.overlay)).toBeUndefined();
	// Forward lands on the chat's entry, closed; the next article doesn't
	// take it, so its chat stays closed.
	await page.goForward();
	await reader(page).getByRole("button", { name: "Next article" }).click();
	await expect(reader(page).getByText(/Second article text/)).toBeVisible();
	await expect(drawer).toBeHidden();
	expect(await page.evaluate(() => history.state?.reopen)).toBeUndefined();
});

test("a reload with the chat open opens it again", async ({ page }) => {
	await serve(page, {
		messages: [message("user", "Quoi de neuf ?")],
		text_changed: false,
	});
	await page.goto("/item/1");
	await chatButton(page).click();
	const drawer = page.getByRole("dialog", { name: "Chat" });
	await expect(drawer.getByText("Quoi de neuf ?")).toBeVisible();
	await page.reload();
	await expect(drawer.getByText("Quoi de neuf ?")).toBeVisible();
});

test("the question box stays above a phone's keyboard", async ({
	page,
	isMobile,
}) => {
	test.skip(!isMobile, "A phone's keyboard");
	await serve(page, { messages: [], text_changed: false });
	await page.goto("/item/1");
	await chatButton(page).click();
	const drawer = page.getByRole("dialog", { name: "Chat" });
	await expect(drawer.getByRole("textbox", { name: "Question" })).toBeFocused();
	// On iOS the keyboard shrinks only the visual viewport, whose height
	// React Aria passes to the overlay; no emulator opens a keyboard, so set
	// it.
	const visible = await page.evaluate(() => {
		const height = Math.round(window.innerHeight / 2);
		const overlay = document.querySelector('[role="dialog"]')?.parentElement
			?.parentElement as HTMLElement;
		overlay.style.setProperty("--visual-viewport-height", `${height}px`);
		return height;
	});
	for (const control of [
		drawer.getByRole("textbox", { name: "Question" }),
		drawer.getByRole("button", { name: "Send" }),
	]) {
		const box = await control.boundingBox();
		expect(box && box.y + box.height).toBeLessThanOrEqual(visible);
	}
	await expect(drawer.getByRole("heading", { name: "Chat" })).toBeInViewport();
});

// What Android does with the keyboard: the layout viewport itself gets
// shorter (interactive-widget=resizes-content), as when a window resizes.
for (const [width, height, keyboards] of [
	[320, 568, [300, 348, 0]],
	[412, 839, [300, 348, 0]],
	[600, 960, [300, 348, 0]],
	// On its side.
	[740, 360, [150, 170, 0]],
] as const) {
	test(`the chat follows the keyboard at ${width}x${height}`, async ({
		page,
		isMobile,
	}) => {
		test.skip(!isMobile, "A phone's keyboard");
		await page.setViewportSize({ width, height });
		const lines = Array.from({ length: 12 }, (_, index) =>
			message(
				index % 2 ? "assistant" : "user",
				`Ligne ${index + 1}. ${"Le noyau consomme moins. ".repeat(8)}`,
			),
		);
		await serve(page, { messages: lines, text_changed: false });
		await page.goto("/item/1");
		// Under 352 px, Chat is in ⋯.
		if (width < 352) {
			await page.getByRole("button", { name: "More actions" }).click();
			await page.getByRole("menuitem", { name: "Chat" }).click();
		} else await chatButton(page).click();
		const drawer = page.getByRole("dialog", { name: "Chat" });
		const box = drawer.getByRole("textbox", { name: "Question" });
		const newest = drawer.getByText(/^Ligne 12\./);
		await expect(newest).toBeInViewport({ ratio: 1 });
		const list = await newest.evaluateHandle((element) => {
			let parent = element.parentElement as HTMLElement;
			while (getComputedStyle(parent).overflowY !== "auto")
				parent = parent.parentElement as HTMLElement;
			return parent;
		});
		const edge = () =>
			list.evaluate((element) =>
				Math.round(
					element.scrollHeight - element.scrollTop - element.clientHeight,
				),
			);
		const expectUsable = async (visible: number) => {
			await expect(async () => {
				for (const control of [
					box,
					drawer.getByRole("button", { name: "Send" }),
				]) {
					const bounds = await control.boundingBox();
					expect(bounds && bounds.y + bounds.height).toBeLessThanOrEqual(
						visible,
					);
				}
			}).toPass();
			await expect(
				drawer.getByRole("heading", { name: "Chat" }),
			).toBeInViewport();
		};
		// It opens, shows another row of keys, closes: the newest message
		// stays in view above the question box.
		const start = await edge();
		for (const keyboard of keyboards) {
			await page.setViewportSize({ width, height: height - keyboard });
			await expectUsable(height - keyboard);
			await expect.poll(edge).toBe(start);
		}
		// Scrolled back, the conversation keeps what its bottom edge showed.
		await list.evaluate((element) => {
			element.scrollTop -= 200;
		});
		const away = await edge();
		expect(away).toBeGreaterThan(start);
		for (const keyboard of keyboards) {
			await page.setViewportSize({ width, height: height - keyboard });
			await expectUsable(height - keyboard);
			await expect.poll(edge).toBe(away);
		}
		// As in Safari, whose own scroll comes first and short of the end.
		await list.evaluate((element) => {
			element.style.flex = "none";
			element.style.height = `${element.clientHeight + 100}px`;
			element.scrollTop -= 90;
			element.dispatchEvent(new Event("scroll"));
		});
		await expect.poll(edge).toBe(away);
		await list.evaluate((element) => element.removeAttribute("style"));
		await expect.poll(edge).toBe(away);
		// A question box that grows takes its room the same way.
		await box.fill("Une\nquestion\nsur\nplusieurs\nlignes\ndu\ntexte");
		await expect.poll(edge).toBe(away);
	});
}

test("a stale measure of the visible area leaves the drawer in the page", async ({
	page,
	isMobile,
}) => {
	test.skip(!isMobile, "A phone's keyboard");
	await serve(page, { messages: [], text_changed: false });
	await page.goto("/item/1");
	await chatButton(page).click();
	const drawer = page.getByRole("dialog", { name: "Chat" });
	await expect(drawer.getByRole("textbox", { name: "Question" })).toBeFocused();
	// React Aria doesn't measure while the page is pinch-zoomed: the height
	// it gave before the keyboard stays.
	const visible = await page.evaluate(() => {
		const element = document.querySelector('[role="dialog"]')
			?.parentElement as HTMLElement;
		element.style.setProperty(
			"--visual-viewport-height",
			`${window.innerHeight}px`,
		);
		return window.innerHeight - 300;
	});
	await page.setViewportSize({
		width: page.viewportSize()?.width ?? 412,
		height: visible,
	});
	for (const control of [
		drawer.getByRole("textbox", { name: "Question" }),
		drawer.getByRole("button", { name: "Send" }),
	]) {
		await expect(control).toBeInViewport({ ratio: 1 });
	}
});

test("c opens the chat", async ({ page, isMobile }) => {
	test.skip(isMobile, "Keyboard shortcuts run on the desktop");
	await serve(page, { messages: [], text_changed: false });
	await page.goto("/item/1");
	await expect(reader(page).getByText(/consomme moins/)).toBeVisible();
	await page.keyboard.press("c");
	await expect(page.getByRole("dialog", { name: "Chat" })).toBeVisible();
});

test("Stop before an answer gives the question back", async ({ page }) => {
	await serve(page, { messages: [], text_changed: false }, [
		{ body: answer("Trop tard."), delay: 5000 },
	]);
	await page.goto("/item/1");
	await chatButton(page).click();
	const drawer = page.getByRole("dialog", { name: "Chat" });
	const question = drawer.getByRole("textbox", { name: "Question" });
	await question.fill("Une question ?");
	await drawer.getByRole("button", { name: "Send" }).click();
	const stop = drawer.getByRole("button", { name: "Stop" });
	await stop.click();
	await expect(stop).toHaveCount(0);
	await expect(question).toHaveValue("Une question ?");
	await expect(question).toBeFocused();
});

test("a failed answer says why and keeps the question", async ({ page }) => {
	await serve(page, { messages: [], text_changed: false }, [
		{
			body: 'event: error\ndata: {"code": "ai_bad_key", "detail": "Refused (401)."}\n\n',
		},
	]);
	await page.goto("/item/1");
	await chatButton(page).click();
	const drawer = page.getByRole("dialog", { name: "Chat" });
	const question = drawer.getByRole("textbox", { name: "Question" });
	await question.fill("Une question ?");
	await question.press("Enter");
	await expect(drawer.getByRole("alert")).toContainText(
		"Your AI provider refused the API key.",
	);
	await expect(
		drawer.getByRole("link", { name: "AI providers" }),
	).toHaveAttribute("href", "/settings#providers");
	await expect(question).toHaveValue("Une question ?");
	await expectAccessibleInBothSchemes(page, { screenshot: "chat-error" });
});

test("an error after part of an answer gives the question back", async ({
	page,
}) => {
	await serve(page, { messages: [], text_changed: false }, [
		{
			body:
				'event: delta\ndata: {"text": "Il consomme"}\n\n' +
				'event: error\ndata: {"code": "ai_unavailable", "detail": "Down."}\n\n',
		},
	]);
	await page.goto("/item/1");
	await chatButton(page).click();
	const drawer = page.getByRole("dialog", { name: "Chat" });
	const question = drawer.getByRole("textbox", { name: "Question" });
	await question.fill("Une question ?");
	await question.press("Enter");
	await expect(drawer.getByRole("alert")).toBeVisible();
	await expect(question).toHaveValue("Une question ?");
});

test("a conversation changed meanwhile is read again", async ({ page }) => {
	const { reads } = await serve(page, { messages: [], text_changed: false }, [
		{
			body: 'event: error\ndata: {"code": "chat_changed", "detail": "The conversation changed meanwhile: reload it."}\n\n',
		},
	]);
	await page.goto("/item/1");
	await chatButton(page).click();
	const drawer = page.getByRole("dialog", { name: "Chat" });
	const question = drawer.getByRole("textbox", { name: "Question" });
	await question.fill("Une question ?");
	await question.press("Enter");
	await expect(drawer.getByRole("alert")).toBeVisible();
	await expect.poll(reads).toBe(2);
	await expect(question).toHaveValue("Une question ?");
});

const SAVED: Chat = {
	messages: [
		message("user", "Quoi de neuf ?"),
		message("assistant", "Un nouveau pilote."),
		message("user", "Et la veille ?"),
		message("assistant", "Elle consomme moins."),
	],
	text_changed: false,
};
const LAST_TURN = { index: 2, question: "Et la veille ?" };

test("a long conversation asks before it is sent", async ({ page }) => {
	const confirm = {
		body: 'event: confirm\ndata: {"tokens":62000,"cost":0.06}\n\n',
	};
	const { sent } = await serve(page, { messages: [], text_changed: false }, [
		confirm,
		confirm,
		confirm,
		{ body: answer("Il consomme moins en veille.") },
	]);
	await page.goto("/item/1");
	await chatButton(page).click();
	const drawer = page.getByRole("dialog", { name: "Chat" });
	const question = drawer.getByRole("textbox", { name: "Question" });
	await question.fill("Que change cette version ?");
	await question.press("Enter");
	const asking = drawer.getByRole("alert");
	await expect(asking).toContainText(
		"This conversation makes a long prompt: an estimated 62,000 tokens, $0.06. Send it?",
	);
	await expect(drawer.getByText("Que change cette version ?")).toBeVisible();
	await expectAccessibleInBothSchemes(page, { screenshot: "chat-long" });

	// Closed and opened again, it still asks.
	await page.keyboard.press("Escape");
	await expect(drawer).toHaveCount(0);
	await chatButton(page).click();
	await expect(asking).toContainText("62,000 tokens");
	await expect(drawer.getByText("Que change cette version ?")).toBeVisible();

	// Not now gives the question back, before what was typed meanwhile.
	await question.fill("Et le prix ?");
	await asking.getByRole("button", { name: "Not now" }).click();
	await expect(question).toHaveValue(
		"Que change cette version ?\n\nEt le prix ?",
	);
	await question.fill("Que change cette version ?");
	await question.press("Enter");
	await asking.getByRole("button", { name: "Not now" }).click();
	await expect(asking).toHaveCount(0);
	await expect(question).toHaveValue("Que change cette version ?");
	await expect(question).toBeFocused();

	await question.press("Enter");
	await asking.getByRole("button", { name: "Send" }).click();
	await expect(drawer.getByText("Il consomme moins")).toBeVisible();
	await expect(asking).toHaveCount(0);
	const asked = { action: "ask", question: "Que change cette version ?" };
	expect(sent).toEqual([asked, asked, asked, { ...asked, confirmed: true }]);
});

test("Regenerate replaces the last answer", async ({ page }) => {
	const { sent } = await serve(page, SAVED, [
		{ body: answer("Elle dure plus longtemps.", 3) },
	]);
	await page.goto("/item/1");
	await chatButton(page).click();
	const drawer = page.getByRole("dialog", { name: "Chat" });
	await expect(drawer.getByText("Elle consomme moins.")).toBeVisible();
	// Only the last answer and the last question can be replaced.
	await expect(
		drawer.getByRole("button", { name: "Regenerate answer" }),
	).toHaveCount(1);
	await expect(
		drawer.getByRole("button", { name: "Edit question" }),
	).toHaveCount(1);
	await expectAccessibleInBothSchemes(page, { screenshot: "chat-actions" });
	await drawer.getByRole("button", { name: "Regenerate answer" }).click();
	await expect(drawer.getByText("Elle dure plus longtemps.")).toBeVisible();
	// Its button goes while the answer is written: the box takes the focus.
	await expect(drawer.getByRole("textbox", { name: "Question" })).toBeFocused();
	await expect(drawer.getByText("Elle consomme moins.")).toHaveCount(0);
	await expect(drawer.getByText("Et la veille ?")).toHaveCount(1);
	await expect(drawer.getByText("Un nouveau pilote.")).toBeVisible();
	expect(sent).toEqual([{ action: "regenerate", replaces: LAST_TURN }]);
});

test("Edit sends the last question again, changed", async ({ page }) => {
	const { sent } = await serve(page, SAVED, [
		{ body: answer("Elle dure deux fois plus.", 3) },
	]);
	await page.goto("/item/1");
	await chatButton(page).click();
	const drawer = page.getByRole("dialog", { name: "Chat" });
	await drawer.getByRole("button", { name: "Edit question" }).click();
	const question = drawer.getByRole("textbox", { name: "Question" });
	await expect(question).toBeFocused();
	await expect(question).toHaveValue("Et la veille ?");
	await expect(drawer).toContainText("Editing the last question");
	// Nothing else replaces the conversation meanwhile.
	await expect(
		drawer.getByRole("button", { name: "Regenerate answer" }),
	).toHaveCount(0);
	await expect(
		drawer.getByRole("button", { name: "Clear conversation" }),
	).toHaveCount(0);
	// Cancel leaves it as it was.
	await drawer.getByRole("button", { name: "Cancel" }).click();
	await expect(question).toHaveValue("");
	await expect(drawer).not.toContainText("Editing the last question");

	await drawer.getByRole("button", { name: "Edit question" }).click();
	await question.fill("Et la batterie ?");
	await question.press("Enter");
	await expect(drawer.getByText("Elle dure deux fois plus.")).toBeVisible();
	await expect(drawer.getByText("Et la batterie ?")).toBeVisible();
	await expect(drawer.getByText("Et la veille ?")).toHaveCount(0);
	await expect(drawer.getByText("Elle consomme moins.")).toHaveCount(0);
	await expect(drawer.getByText("Quoi de neuf ?")).toBeVisible();
	await expect(drawer).not.toContainText("Editing the last question");
	expect(sent).toEqual([
		{ action: "edit", question: "Et la batterie ?", replaces: LAST_TURN },
	]);
});

test("an edit of a turn another tab went past becomes a new question", async ({
	page,
}) => {
	const chat = structuredClone(SAVED);
	const { sent } = await serve(page, chat, [
		{
			body: 'event: error\ndata: {"code": "chat_changed", "detail": "The conversation changed meanwhile: reload it."}\n\n',
		},
		{ body: answer("Elle dure deux fois plus.", 7) },
	]);
	await page.goto("/item/1");
	await chatButton(page).click();
	const drawer = page.getByRole("dialog", { name: "Chat" });
	await drawer.getByRole("button", { name: "Edit question" }).click();
	const question = drawer.getByRole("textbox", { name: "Question" });
	await question.fill("Et la batterie ?");
	// Asked in the other tab meanwhile.
	chat.messages.push(
		message("user", "Et le prix ?"),
		message("assistant", "Il ne change pas."),
	);
	await question.press("Enter");
	await expect(drawer.getByRole("alert")).toContainText(
		"This conversation changed meanwhile",
	);
	await expect(drawer.getByText("Il ne change pas.")).toBeVisible();
	await expect(drawer).not.toContainText("Editing the last question");
	await expect(question).toHaveValue("Et la batterie ?");

	await question.press("Enter");
	await expect(drawer.getByText("Elle dure deux fois plus.")).toBeVisible();
	await expect(drawer.getByText("Et le prix ?")).toBeVisible();
	expect(sent).toEqual([
		{ action: "edit", question: "Et la batterie ?", replaces: LAST_TURN },
		{ action: "ask", question: "Et la batterie ?" },
	]);
});

test("Copy puts a message on the clipboard", async ({ page, context }) => {
	await context.grantPermissions(["clipboard-read", "clipboard-write"]);
	await serve(page, {
		messages: [
			message("user", "Quoi de neuf ?"),
			message("assistant", "Un **nouveau** pilote."),
		],
		text_changed: false,
	});
	await page.goto("/item/1");
	await chatButton(page).click();
	const drawer = page.getByRole("dialog", { name: "Chat" });
	await drawer.getByRole("button", { name: "Copy answer" }).click();
	await expect(page.getByRole("alertdialog")).toContainText("Copied");
	// The answer's Markdown.
	expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
		"Un **nouveau** pilote.",
	);
	await drawer.getByRole("button", { name: "Copy question" }).click();
	await expect
		.poll(() => page.evaluate(() => navigator.clipboard.readText()))
		.toBe("Quoi de neuf ?");
});

test("Clear deletes the conversation once confirmed", async ({ page }) => {
	const { clears } = await serve(page, SAVED);
	await page.goto("/item/1");
	await chatButton(page).click();
	const drawer = page.getByRole("dialog", { name: "Chat" });
	const clear = drawer.getByRole("button", { name: "Clear conversation" });
	await clear.click();
	const confirm = page.getByRole("alertdialog", {
		name: "Clear this conversation?",
	});
	await confirm.getByRole("button", { name: "Cancel" }).click();
	await expect(confirm).toBeHidden();
	await expect(drawer.getByText("Quoi de neuf ?")).toBeVisible();
	expect(clears()).toBe(0);

	await clear.click();
	await expect(confirm).toHaveAccessibleDescription(/deleted for good/);
	await confirm.getByRole("button", { name: "Clear" }).click();
	// A failure says so in the dialog, which stays open.
	await expect(confirm.getByRole("alert")).toContainText(
		"Feedora failed to handle this.",
	);
	await expect(drawer.getByText("Quoi de neuf ?")).toBeVisible();
	await confirm.getByRole("button", { name: "Clear" }).click();
	await expect(confirm).toBeHidden();
	await expect(drawer.getByText("Quoi de neuf ?")).toHaveCount(0);
	await expect(clear).toHaveCount(0);
	expect(clears()).toBe(2);
	await expect(drawer.getByRole("textbox", { name: "Question" })).toBeFocused();
});

test("Clear says at once that Feedora can't be reached, and isn't sent later", async ({
	page,
}) => {
	const { clears } = await serve(page, SAVED);
	await page.goto("/item/1");
	await chatButton(page).click();
	const drawer = page.getByRole("dialog", { name: "Chat" });
	await drawer.getByRole("button", { name: "Clear conversation" }).click();
	const confirm = page.getByRole("alertdialog", {
		name: "Clear this conversation?",
	});
	await goOffline(page);
	await confirm.getByRole("button", { name: "Clear" }).click();
	await expect(confirm.getByRole("alert")).toContainText(
		"Feedora can't be reached.",
	);
	await confirm.getByRole("button", { name: "Cancel" }).click();
	await expect(confirm).toBeHidden();

	await goOnline(page);
	await expect(drawer.getByText("Quoi de neuf ?")).toBeVisible();
	expect(clears()).toBe(0);
});

test("a question answered before its connection was lost leaves the box", async ({
	page,
}) => {
	const chat: Chat = { messages: [], text_changed: false };
	await serve(page, chat);
	let isAnswered = false;
	await page.route("/api/items/1/chat", (route) => {
		if (route.request().method() === "GET") return route.fallback();
		if (isAnswered)
			chat.messages = [
				message("user", "Quoi de neuf ?"),
				message("assistant", "Un pilote."),
			];
		return route.abort();
	});
	await page.goto("/item/1");
	await chatButton(page).click();
	const drawer = page.getByRole("dialog", { name: "Chat" });
	const box = drawer.getByRole("textbox", { name: "Question" });
	await box.fill("Quoi de neuf ?");
	await box.press("Enter");
	// Nothing was stored: it can be sent again.
	await expect(drawer.getByRole("alert")).toContainText("can't be reached");
	await expect(box).toHaveValue("Quoi de neuf ?");

	isAnswered = true;
	await box.press("Enter");
	await expect(drawer.getByText("Un pilote.")).toBeVisible();
	await expect(box).toHaveValue("");
	await expect(drawer.getByRole("alert")).toHaveCount(0);
});
