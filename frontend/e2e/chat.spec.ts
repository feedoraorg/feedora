import { expect, type Page, test } from "@playwright/test";
import type { Chat, ChatMessage, Item, ItemRow } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { DEFAULT_SETTINGS, serveStatus } from "./status";

const ITEM: Item = {
	id: 1,
	title: "Le noyau Linux 6.18 améliore la gestion de l'énergie",
	url: "https://feedora.example.com/1",
	author: null,
	published_at: "2026-11-03T09:30:00Z",
	first_seen_at: "2026-11-03T09:45:00Z",
	sources: [{ id: 1, title: "Le Monde", comments_url: null }],
	text: "Le noyau consomme moins d'énergie en veille.",
	content_from: "page",
	has_feed_text: false,
	lang: "fr",
	expected_seconds: 100,
	read: true,
	starred: false,
	feedback: null,
	summary: null,
	has_discussion: false,
	discussion_summary: null,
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

/** Serves the article and its conversation `chat`, answering each question
    with the next of `answers`; records the requests. */
async function serve(page: Page, chat: Chat, answers: Answer[] = []) {
	const row: ItemRow = {
		id: ITEM.id,
		title: ITEM.title,
		url: ITEM.url,
		sources: [{ id: 1, title: "Le Monde" }],
		published_at: null,
		first_seen_at: new Date().toISOString(),
		read: true,
		starred: false,
		label: null,
	};
	await serveStatus(page, { time_zone: "Europe/Paris" }, [], {
		items: [row],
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
	await page.route("/api/items/1", (route) => route.fulfill({ json: ITEM }));
	const sent: unknown[] = [];
	let reads = 0;
	await page.route("/api/items/1/chat", async (route) => {
		if (route.request().method() === "GET") {
			reads += 1;
			return route.fulfill({ json: chat });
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
	return { sent, reads: () => reads };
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
	await serve(page, {
		messages: [
			message("user", "Quoi de neuf ?"),
			message("assistant", "Un nouveau pilote."),
		],
		text_changed: true,
	});
	await page.goto("/item/1");
	await chatButton(page).click();
	const drawer = page.getByRole("dialog", { name: "Chat" });
	await expect(drawer.getByText("Quoi de neuf ?")).toBeVisible();
	await expect(drawer.getByText("Un nouveau pilote.")).toBeVisible();
	await expect(drawer).toContainText(
		"The article's text changed since this conversation started.",
	);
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
