// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Locator, type Page, test } from "@playwright/test";
import type {
	ArticleTranslation,
	Highlight,
	Item,
	ItemRow,
} from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { settled } from "./settled";
import { serveStatus } from "./status";

const TEXT =
	"The kernel saves energy when idle. A new driver arrives in this release.\n\nThe kernel saves energy again, in a second paragraph.";

const ITEM: Item = {
	id: 1,
	title: "The kernel saves energy",
	url: "https://feedora.example.com/1",
	author: null,
	published_at: "2026-11-03T09:30:00Z",
	first_seen_at: "2026-11-03T09:45:00Z",
	listed_at: "2026-11-03T09:30:00Z",
	sources: [{ id: 1, title: "LWN", comments_url: null, comments_site: null }],
	text: TEXT,
	content_from: "page",
	text_removed: false,
	page_blocked: null,
	has_feed_text: false,
	own_text: false,
	media: null,
	lang: "en",
	expected_seconds: 60,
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

// The second "saves energy", told apart by its context.
const SECOND: Highlight = {
	id: 7,
	item_id: 1,
	quote: "saves energy",
	prefix: "this release. The kernel ",
	suffix: " again, in a second paragraph.",
	start: 0,
	note: null,
	created_at: "2026-12-12T10:00:00Z",
};

type Request = { method: string; url: string; body: unknown };

async function serve(page: Page, item: Item): Promise<Request[]> {
	const row: ItemRow = {
		id: item.id,
		title: item.title,
		url: item.url,
		sources: [{ id: 1, title: "LWN" }],
		published_at: null,
		first_seen_at: new Date().toISOString(),
		listed_at: new Date().toISOString(),
		read: true,
		starred: false,
		picked: false,
		label: null,
		story_others: 0,
		picture: null,
	};
	await serveStatus(page, {}, [], {
		items: [row],
		next_cursor: null,
		newest: "newest-1",
	});
	await page.route(`/api/items/${item.id}`, (route) =>
		route.fulfill({ json: item }),
	);
	const requests: Request[] = [];
	let id = 100;
	await page.route(/\/api\/(items\/\d+\/)?highlights(\/\d+)?$/, (route) => {
		const request = route.request();
		const body = request.postDataJSON();
		requests.push({ method: request.method(), url: request.url(), body });
		if (request.method() === "DELETE") return route.fulfill({ status: 204 });
		const { merges: _, ...anchor } = body;
		return route.fulfill({
			status: 201,
			json: {
				id: id++,
				item_id: item.id,
				note: null,
				created_at: "2026-12-13T10:00:00Z",
				...anchor,
			},
		});
	});
	return requests;
}

function reader(page: Page) {
	return page.getByRole("region", { name: "Article", exact: true });
}

/** The painted highlights' texts, in reading order. */
function painted(page: Page): Promise<string[]> {
	return page.evaluate(() => {
		const registered = CSS.highlights.get("feedora-highlight");
		return registered
			? [...(registered as Set<AbstractRange>)]
					.map((range) => {
						const live = document.createRange();
						live.setStart(range.startContainer, range.startOffset);
						live.setEnd(range.endContainer, range.endOffset);
						return live;
					})
					.sort((a, b) => a.compareBoundaryPoints(Range.START_TO_START, b))
					.map((range) => range.toString())
			: [];
	});
}

/** Selects `text`, the `nth` time it occurs in the article's body. */
async function select(page: Page, text: string, nth = 0) {
	await page.evaluate(
		([wanted, n]) => {
			const body = document.querySelector("[data-listen]");
			if (!body) throw new Error("no body");
			const walker = document.createTreeWalker(body, NodeFilter.SHOW_TEXT);
			let seen = 0;
			for (let node = walker.nextNode(); node; node = walker.nextNode()) {
				const data = (node as Text).data;
				let at = data.indexOf(wanted as string);
				while (at !== -1) {
					if (seen++ === n) {
						const range = document.createRange();
						range.setStart(node, at);
						range.setEnd(node, at + (wanted as string).length);
						getSelection()?.removeAllRanges();
						getSelection()?.addRange(range);
						return;
					}
					at = data.indexOf(wanted as string, at + 1);
				}
			}
			throw new Error(`not found: ${wanted}`);
		},
		[text, nth] as const,
	);
}

/** Clicks the middle of `text`, the `nth` time it occurs. */
async function clickOn(page: Page, text: string, nth = 0, by = "mouse") {
	const box = await page.evaluate(
		([wanted, n]) => {
			const body = document.querySelector("[data-listen]");
			const walker = document.createTreeWalker(
				body as Node,
				NodeFilter.SHOW_TEXT,
			);
			let seen = 0;
			for (let node = walker.nextNode(); node; node = walker.nextNode()) {
				const data = (node as Text).data;
				let at = data.indexOf(wanted as string);
				while (at !== -1) {
					if (seen++ === n) {
						const range = document.createRange();
						range.setStart(node, at);
						range.setEnd(node, at + (wanted as string).length);
						const rect = range.getBoundingClientRect();
						return { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 };
					}
					at = data.indexOf(wanted as string, at + 1);
				}
			}
			throw new Error(`not found: ${wanted}`);
		},
		[text, nth] as const,
	);
	if (by === "touch") await page.touchscreen.tap(box.x, box.y);
	else await page.mouse.click(box.x, box.y);
}

test("selected text is highlighted from its bar, merged with what it touches", async ({
	page,
	isMobile,
}) => {
	const requests = await serve(page, ITEM);
	await page.goto("/item/1");
	await expect(reader(page).getByText(/A new driver/)).toBeVisible();
	expect(await painted(page)).toEqual([]);

	await select(page, "new driver");
	const bar = page.getByRole("toolbar", { name: "Selected text" });
	await expect(bar).toBeVisible();
	// Copy is the system's own on a touch screen.
	await expect(bar.getByRole("button", { name: "Copy" })).toHaveCount(
		isMobile ? 0 : 1,
	);
	await bar.getByRole("button", { name: "Highlight" }).click();
	await expect(bar).toHaveCount(0);
	await expect.poll(() => painted(page)).toEqual(["new driver"]);
	expect(requests[0]).toMatchObject({
		method: "POST",
		body: {
			quote: "new driver",
			prefix: "ernel saves energy when idle. A ",
			suffix: " arrives in this release. The ke",
			start: TEXT.indexOf("new driver"),
			note: null,
			merges: [],
		},
	});
	await expect(reader(page).getByRole("status").first()).toHaveText(
		"Highlighted",
	);

	// A selection that touches it grows it into one.
	await select(page, "driver arrives");
	await page.getByRole("button", { name: "Highlight", exact: true }).click();
	await expect.poll(() => painted(page)).toEqual(["new driver arrives"]);
	expect(requests[1]).toMatchObject({
		method: "POST",
		body: { quote: "new driver arrives", merges: [100] },
	});
});

test("a selection too long to highlight says so", async ({
	page,
	isMobile,
}) => {
	const long = "word ".repeat(1_001).trim();
	await serve(page, { ...ITEM, text: `Short.\n\n${long}` });
	await page.goto("/item/1");
	await expect(reader(page).getByText(/^word word/)).toBeVisible();
	await select(page, long);
	const bar = page.getByRole("toolbar", { name: "Selected text" });
	await expect(bar).toContainText(
		"Too long to highlight (5,000 characters at most)",
	);
	await expect(bar.getByRole("button", { name: "Highlight" })).toHaveCount(0);
	if (!isMobile) await expectAccessibleInBothSchemes(page);
	await select(page, "Short");
	await expect(bar.getByRole("button", { name: "Highlight" })).toBeVisible();
	await expect(bar).not.toContainText("Too long");
});

test("notes too long to join say why the highlight isn't made", async ({
	page,
}) => {
	await serve(page, { ...ITEM, highlights: [SECOND] });
	await page.route("/api/items/1/highlights", (route) =>
		route.fulfill({
			status: 422,
			contentType: "application/problem+json",
			json: { code: "notes_too_long", detail: "Too long." },
		}),
	);
	await page.goto("/item/1");
	await expect.poll(() => painted(page)).toEqual(["saves energy"]);
	await select(page, "energy again");
	await page.getByRole("button", { name: "Highlight", exact: true }).click();
	await expect(
		page.getByText(
			"These highlights' notes are too long to join. Shorten one first.",
		),
	).toBeVisible();
	// As it was.
	await expect.poll(() => painted(page)).toEqual(["saves energy"]);
});

test("h highlights the selection, and a highlight is found by its context", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, "keyboard");
	const requests = await serve(page, { ...ITEM, highlights: [SECOND] });
	await page.goto("/item/1");
	await expect.poll(() => painted(page)).toEqual(["saves energy"]);
	// The second paragraph's, not the first one's at offset 0.
	const second = await page.evaluate(() => {
		const range = [
			...(CSS.highlights.get("feedora-highlight") as Set<AbstractRange>),
		][0];
		return range?.startContainer.parentElement?.textContent;
	});
	expect(second).toMatch(/^The kernel saves energy again/);

	await select(page, "idle");
	await expect(
		page.getByRole("toolbar", { name: "Selected text" }),
	).toBeVisible();
	await page.keyboard.press("h");
	await expect.poll(() => painted(page)).toEqual(["idle", "saves energy"]);
	expect(requests).toHaveLength(1);
});

test("a highlight's bar copies or removes it, and Undo brings it back", async ({
	page,
	isMobile,
}) => {
	const requests = await serve(page, { ...ITEM, highlights: [SECOND] });
	await page.goto("/item/1");
	await expect.poll(() => painted(page)).toEqual(["saves energy"]);

	await clickOn(page, "saves energy", 1);
	const bar = page.getByRole("toolbar", { name: "Highlight" });
	await expect(bar).toBeVisible();
	await expect(bar.getByRole("button", { name: "Copy" })).toBeVisible();
	if (!isMobile) await expectAccessibleInBothSchemes(page);
	await bar.getByRole("button", { name: "Remove" }).click();
	await expect.poll(() => painted(page)).toEqual([]);
	expect(requests[0]).toMatchObject({ method: "DELETE" });
	expect(requests[0]?.url).toMatch(/\/api\/highlights\/7$/);

	await page.getByRole("button", { name: "Undo" }).click();
	await expect.poll(() => painted(page)).toEqual(["saves energy"]);
	expect(requests[1]).toMatchObject({
		method: "POST",
		body: {
			quote: SECOND.quote,
			prefix: SECOND.prefix,
			suffix: SECOND.suffix,
		},
	});

	// A click elsewhere in the text opens nothing.
	await clickOn(page, "idle");
	await settled(page);
	await expect(page.getByRole("toolbar", { name: "Highlight" })).toHaveCount(0);
});

test("a translation shows no highlights and counts the original's", async ({
	page,
}) => {
	const translation: ArticleTranslation = {
		lang: "fr",
		title: "Le noyau économise l’énergie",
		text: "Le noyau économise l’énergie au repos.",
		model: "m",
		created_at: "2026-12-12T10:00:00Z",
		text_changed: false,
	};
	await serve(page, {
		...ITEM,
		highlights: [SECOND],
		translations: [translation],
	});
	await page.goto("/item/1");
	const article = reader(page);
	await expect(article.getByText(/au repos/)).toBeVisible();
	await expect(article.getByText(/1 highlight on the original/)).toBeVisible();
	expect(await painted(page)).toEqual([]);

	await select(page, "repos");
	const bar = page.getByRole("toolbar", { name: "Selected text" });
	await expect(bar.getByRole("button", { name: "Highlight" })).toHaveCount(0);
	await bar.getByRole("button", { name: "Show original" }).click();
	await expect(article.getByText(/A new driver/)).toBeVisible();
	await expect.poll(() => painted(page)).toEqual(["saves energy"]);
});

/** The texts underlined as having a note, in reading order. */
function noted(page: Page): Promise<string[]> {
	return page.evaluate(() => {
		const registered = CSS.highlights.get("feedora-noted");
		return registered
			? [...(registered as Set<AbstractRange>)].map((range) => {
					const live = document.createRange();
					live.setStart(range.startContainer, range.startOffset);
					live.setEnd(range.endContainer, range.endOffset);
					return live.toString();
				})
			: [];
	});
}

test("Note highlights the selection and keeps a note, which can be cleared", async ({
	page,
	isMobile,
}) => {
	const requests = await serve(page, ITEM);
	await page.goto("/item/1");
	await expect(reader(page).getByText(/A new driver/)).toBeVisible();

	await select(page, "new driver");
	await page
		.getByRole("toolbar", { name: "Selected text" })
		.getByRole("button", { name: "Note" })
		.click();
	const dialog = page.getByRole("dialog", { name: "Note" });
	await expect(dialog.getByText("new driver")).toBeVisible();
	await expect.poll(() => painted(page)).toEqual(["new driver"]);
	if (!isMobile) await expectAccessibleInBothSchemes(page);
	await dialog.getByRole("textbox", { name: "Note" }).fill("Check the driver");
	await dialog.getByRole("button", { name: "Save" }).click();
	await expect(dialog).toHaveCount(0);
	await expect.poll(() => noted(page)).toEqual(["new driver"]);
	expect(requests.map((request) => request.method)).toEqual(["POST", "PATCH"]);
	expect(requests[1]?.body).toEqual({ note: "Check the driver", was: null });

	await clickOn(page, "driver");
	await page
		.getByRole("toolbar", { name: "Highlight" })
		.getByRole("button", { name: "Note" })
		.click();
	const box = dialog.getByRole("textbox", { name: "Note" });
	await expect(box).toHaveValue("Check the driver");
	await box.fill("");
	await dialog.getByRole("button", { name: "Save" }).click();
	await expect.poll(() => noted(page)).toEqual([]);
	expect(requests[2]).toMatchObject({ method: "PATCH", body: { note: null } });
	expect(await painted(page)).toEqual(["new driver"]);
});

test("a tap on a highlight opens its bar at once", async ({
	page,
	isMobile,
}) => {
	test.skip(!isMobile, "touch");
	await serve(page, { ...ITEM, highlights: [SECOND] });
	// Time is paused once the text shows: a bar that waited for a second tap
	// would never open.
	await page.clock.install();
	await page.goto("/item/1");
	await expect.poll(() => painted(page)).toEqual(["saves energy"]);
	await page.clock.pauseAt(await page.evaluate(() => Date.now() + 1000));
	await clickOn(page, "saves energy", 1, "touch");
	await page.clock.runFor(100);
	await expect(page.getByRole("toolbar", { name: "Highlight" })).toBeVisible();
});

test("a toast shows above the selection's bar once the bottom bar is hidden", async ({
	page,
	isMobile,
}) => {
	test.skip(!isMobile, "touch");
	const text = `${TEXT}\n\n${"A line of the article.\n\n".repeat(60)}The last words.`;
	await serve(page, { ...ITEM, text });
	await page.route("/api/items/1/highlights", (route) =>
		route.fulfill({ status: 500, json: {} }),
	);
	await page.goto("/item/1");
	await expect(reader(page).getByText(/A new driver/)).toBeVisible();
	// Reading on hides the article's bottom bar.
	await page.mouse.move(200, 400);
	await page.mouse.wheel(0, 600);
	await expect(page.locator("[data-hidden]")).toHaveCount(1);
	const bar = page.getByRole("toolbar", { name: "Selected text" });
	const highlight = bar.getByRole("button", { name: "Highlight" });
	await select(page, "A line of the article.", 30);
	await highlight.click();
	const toast = page.getByRole("alertdialog");
	await expect(toast).toContainText("Couldn't save the highlight.");
	await select(page, "A line of the article.", 30);
	await expect(highlight).toBeVisible();
	await settled(page);
	const shown = await toast.boundingBox();
	const top = (await bar.boundingBox())?.y ?? 0;
	expect((shown?.y ?? top) + (shown?.height ?? 1)).toBeLessThanOrEqual(top);
});

test("the ⋯ menu lists the highlights, goes to one and removes a lost one", async ({
	page,
	isMobile,
}) => {
	const filler = Array.from(
		{ length: 40 },
		(_, n) => `Paragraph ${n + 1} says little about the kernel.`,
	).join("\n\n");
	const address = `https://feedora.example.com/${"path".repeat(60)}`;
	const last: Highlight = {
		...SECOND,
		id: 8,
		quote: "the very end",
		prefix: "",
		suffix: "",
		start: 0,
		note: `Read this first ${address}`,
	};
	const lost: Highlight = {
		...SECOND,
		id: 9,
		quote: "words now gone",
		start: 5,
	};
	const requests = await serve(page, {
		...ITEM,
		text: `${TEXT}\n\n${filler}\n\nSomething at the very end.`,
		highlights: [SECOND, last, lost],
	});
	await page.goto("/item/1");
	await expect
		.poll(() => painted(page))
		.toEqual(["saves energy", "the very end"]);

	await page.getByRole("button", { name: "More actions" }).click();
	await page.getByRole("menuitem", { name: "Highlights (3)" }).click();
	const dialog = page.getByRole("dialog", { name: "Highlights" });
	await expect(dialog.getByText("Not in the current text")).toBeVisible();
	await expect(
		dialog.getByRole("row", {
			name: "words now gone. Not in the current text",
		}),
	).toBeVisible();
	if (!isMobile) await expectAccessibleInBothSchemes(page);
	await dialog
		.getByRole("row", { name: /words now gone/ })
		.getByRole("button", { name: "More actions" })
		.click();
	await page.getByRole("menuitem", { name: "Remove" }).click();
	await expect(dialog.getByText("words now gone")).toHaveCount(0);
	expect(requests[0]).toMatchObject({ method: "DELETE" });
	expect(requests[0]?.url).toMatch(/\/api\/highlights\/9$/);

	// A long web address in a note wraps within its row.
	const note = dialog.getByText("Read this first");
	await expect(note).toBeVisible();
	const edge = (box: { x: number; width: number } | null) =>
		box ? box.x + box.width : Number.NaN;
	expect(edge(await note.boundingBox())).toBeLessThan(
		edge(await dialog.boundingBox()),
	);
	await dialog.getByRole("row", { name: /the very end/ }).click();
	await expect(dialog).toHaveCount(0);
	await expect(
		reader(page).getByText(/Something at the very end/),
	).toBeInViewport();

	// With text selected, one Escape closes the list.
	await select(page, "very end");
	await page.getByRole("button", { name: "More actions" }).click();
	await page.getByRole("menuitem", { name: "Highlights (2)" }).click();
	await expect(dialog).toBeVisible();
	await page.keyboard.press("Escape");
	await expect(dialog).toHaveCount(0);
});

test("the list's ⋯ edits, copies and removes a highlight from the keyboard, asking before a note goes", async ({
	page,
	context,
	isMobile,
}) => {
	test.skip(isMobile, "the keyboard");
	await context.grantPermissions(["clipboard-read", "clipboard-write"]);
	const first = {
		...SECOND,
		id: 5,
		quote: "new driver",
		prefix: "",
		suffix: "",
	};
	const requests = await serve(page, {
		...ITEM,
		highlights: [first, { ...SECOND, note: "Twice?" }],
	});
	await page.goto("/item/1");
	await expect.poll(() => painted(page)).toHaveLength(2);
	await page.getByRole("button", { name: "More actions" }).focus();
	await page.keyboard.press("Enter");
	await page.getByRole("menuitem", { name: "Highlights (2)" }).press("Enter");
	const dialog = page.getByRole("dialog", { name: "Highlights" });
	const row = dialog.getByRole("row", { name: /new driver/ });
	const more = row.getByRole("button", { name: "More actions" });
	const choose = async (name: string) => {
		await more.focus();
		await page.keyboard.press("Enter");
		await page.getByRole("menuitem", { name }).press("Enter");
	};
	await expect(dialog).toBeVisible();
	// On the row or on its ⋯: either is where the keyboard was.
	const expectFocusIn = (where: Locator) =>
		expect
			.poll(() => where.evaluate((e) => e.contains(document.activeElement)))
			.toBe(true);
	// Tab goes from the row to its ⋯.
	await row.focus();
	await page.keyboard.press("Tab");
	await expect(more).toBeFocused();

	await choose("Copy");
	await expect
		.poll(() => page.evaluate(() => navigator.clipboard.readText()))
		.toBe("new driver");

	await choose("Note");
	const note = page.getByRole("dialog", { name: "Note" });
	await expect(note.getByRole("textbox")).toBeFocused();
	await page.keyboard.type("Ask who wrote it");
	await note.getByRole("button", { name: "Save" }).press("Enter");
	await expect(note).toHaveCount(0);
	await expect(row).toContainText("Ask who wrote it");
	await expectFocusIn(row);

	// With a note, it asks first.
	await choose("Remove");
	const question = page.getByRole("alertdialog", {
		name: "Remove this highlight?",
	});
	await expect(question).toContainText("Ask who wrote it");
	await expectAccessibleInBothSchemes(page, {
		include: '[role="alertdialog"]',
	});
	await question.getByRole("button", { name: "Cancel" }).press("Enter");
	await expect(question).toHaveCount(0);
	await expectFocusIn(row);
	expect(requests.map(({ method }) => method)).toEqual(["PATCH"]);
	await choose("Remove");
	await question.getByRole("button", { name: "Remove" }).press("Enter");
	await expect(row).toHaveCount(0);
	expect(requests.map(({ method }) => method)).toEqual(["PATCH", "DELETE"]);
	// The focus stays in the list, on the row left.
	await expectFocusIn(dialog.getByRole("row"));

	// The list goes with its last one.
	await dialog.getByRole("button", { name: "More actions" }).focus();
	await page.keyboard.press("Enter");
	await page.getByRole("menuitem", { name: "Remove" }).press("Enter");
	await question.getByRole("button", { name: "Remove" }).press("Enter");
	await expect(dialog).toHaveCount(0);
	await expect(
		page.getByRole("button", { name: "More actions" }),
	).toBeFocused();
});

test("Remove in the bar of a highlight with a note asks first", async ({
	page,
	isMobile,
}) => {
	const requests = await serve(page, {
		...ITEM,
		highlights: [{ ...SECOND, note: "Twice?" }],
	});
	await page.goto("/item/1");
	await expect.poll(() => painted(page)).toEqual(["saves energy"]);
	await clickOn(page, "saves energy", 1, isMobile ? "touch" : "mouse");
	await page
		.getByRole("toolbar", { name: "Highlight" })
		.getByRole("button", { name: "Remove" })
		.click();
	const question = page.getByRole("alertdialog", {
		name: "Remove this highlight?",
	});
	await expect(question).toContainText("Twice?");
	expect(requests).toEqual([]);
	await question.getByRole("button", { name: "Remove" }).click();
	await expect.poll(() => painted(page)).toEqual([]);
	expect(requests.map(({ method }) => method)).toEqual(["DELETE"]);
});

test("Copy as Markdown adds the highlights", async ({
	page,
	context,
	isMobile,
}) => {
	test.skip(isMobile, "the clipboard is the same on a phone");
	await context.grantPermissions(["clipboard-read", "clipboard-write"]);
	await serve(page, { ...ITEM, highlights: [{ ...SECOND, note: "Twice?" }] });
	await page.goto("/item/1");
	await expect.poll(() => painted(page)).toEqual(["saves energy"]);
	await page.getByRole("button", { name: "More actions" }).click();
	await page.getByRole("menuitem", { name: "Copy as Markdown" }).click();
	await expect
		.poll(() => page.evaluate(() => navigator.clipboard.readText()))
		.toMatch(/## Highlights\n\n> saves energy\n\nTwice\?\n$/);
});

test("a note that can't be saved stays in its box, which says why", async ({
	page,
	isMobile,
}) => {
	const highlight = {
		id: 5,
		item_id: 1,
		quote: "new driver",
		prefix: "",
		suffix: "",
		start: 2,
		note: null,
		created_at: "2026-12-13T10:00:00Z",
	};
	const requests = await serve(page, { ...ITEM, highlights: [highlight] });
	let answer: "offline" | "gone" | "saved" = "offline";
	// The article may load again meanwhile: without a highlight that is gone.
	await page.route("/api/items/1", (route) =>
		route.fulfill({
			json: { ...ITEM, highlights: answer === "gone" ? [] : [highlight] },
		}),
	);
	await page.route("/api/highlights/*", (route) => {
		if (answer === "offline") return route.abort();
		if (answer === "gone")
			return route.fulfill({
				status: 404,
				contentType: "application/problem+json",
				json: { code: "not_found", detail: "Gone." },
			});
		return route.fulfill({
			json: { ...highlight, id: 100, ...route.request().postDataJSON() },
		});
	});
	await page.goto("/item/1");
	await expect.poll(() => painted(page)).toEqual(["new driver"]);
	await clickOn(page, "driver", 0, isMobile ? "touch" : "mouse");
	await page
		.getByRole("toolbar", { name: "Highlight" })
		.getByRole("button", { name: "Note" })
		.click();
	const dialog = page.getByRole("dialog", { name: "Note" });
	const box = dialog.getByRole("textbox", { name: "Note" });
	const save = dialog.getByRole("button", { name: "Save" });

	// Emoji count once each, as on the server; what is over is kept.
	await box.fill(`${"📚".repeat(1_999)}abc`);
	await expect(dialog).toContainText("Too long: 2,002 of 2,000 characters");
	await save.click();
	await expect(dialog).toBeVisible();
	const note = `${"📚".repeat(1_999)}a`;
	await box.fill(note);
	await expect(dialog).not.toContainText("Too long");

	// Feedora can't be reached: said in the box and by the banner, at once.
	await page.route("/api/status*", (route) => route.abort());
	await save.click();
	await expect(dialog.getByRole("alert")).toContainText("can't be reached");
	await expect(page.getByText("Can't reach Feedora")).toBeVisible();
	await expect(box).toHaveValue(note);
	if (!isMobile) await expectAccessibleInBothSchemes(page);

	// Removed on another device: Save again makes it again.
	answer = "gone";
	await save.click();
	await expect(dialog.getByRole("alert")).toContainText("was removed");
	await expect.poll(() => painted(page)).toEqual([]);
	await expect(box).toHaveValue(note);
	answer = "saved";
	await save.click();
	await expect(dialog).toHaveCount(0);
	await expect.poll(() => noted(page)).toEqual(["new driver"]);
	expect(requests.map((request) => request.method)).toEqual(["POST"]);
});

test("a note changed on another device is shown before it's replaced", async ({
	page,
	isMobile,
}) => {
	let kept: Item["highlights"][number] = {
		id: 5,
		item_id: 1,
		quote: "new driver",
		prefix: "",
		suffix: "",
		start: 2,
		note: "First thought",
		created_at: "2026-12-13T10:00:00Z",
	};
	await serve(page, ITEM);
	await page.route("/api/items/1", (route) =>
		route.fulfill({ json: { ...ITEM, highlights: [kept] } }),
	);
	await page.route("/api/highlights/*", (route) => {
		const { note, was } = route.request().postDataJSON();
		if (was !== kept.note)
			return route.fulfill({
				status: 409,
				contentType: "application/problem+json",
				json: { code: "note_changed", detail: "Changed." },
			});
		kept = { ...kept, note };
		return route.fulfill({ json: kept });
	});
	await page.goto("/item/1");
	await expect.poll(() => painted(page)).toEqual(["new driver"]);
	await clickOn(page, "driver", 0, isMobile ? "touch" : "mouse");
	await page
		.getByRole("toolbar", { name: "Highlight" })
		.getByRole("button", { name: "Note" })
		.click();
	const dialog = page.getByRole("dialog", { name: "Note" });
	const box = dialog.getByRole("textbox", { name: "Note" });
	await expect(box).toHaveValue("First thought");

	kept = { ...kept, note: "Written on the phone" };
	await box.fill("Written on the computer");
	await dialog.getByRole("button", { name: "Save" }).click();
	await expect(dialog.getByRole("alert")).toContainText("Written on the phone");
	await expect(box).toHaveValue("Written on the computer");
	expect(kept.note).toBe("Written on the phone");

	await dialog.getByRole("button", { name: "Save" }).click();
	await expect(dialog).toHaveCount(0);
	expect(kept.note).toBe("Written on the computer");
});

test("a note whose box closed while it was saving opens again when it can't be saved", async ({
	page,
	isMobile,
}) => {
	const highlight = { ...SECOND, quote: "new driver", prefix: "", suffix: "" };
	await serve(page, { ...ITEM, highlights: [highlight] });
	let fail = () => {};
	await page.route("/api/highlights/*", async (route) => {
		await new Promise<void>((resolve) => {
			fail = resolve;
		});
		return route.abort();
	});
	await page.goto("/item/1");
	await expect.poll(() => painted(page)).toEqual(["new driver"]);
	const dialog = page.getByRole("dialog", { name: "Note" });
	const box = dialog.getByRole("textbox", { name: "Note" });
	const open = async () => {
		await clickOn(page, "driver", 0, isMobile ? "touch" : "mouse");
		await page
			.getByRole("toolbar", { name: "Highlight" })
			.getByRole("button", { name: "Note" })
			.click();
	};
	await open();
	await box.fill("Written by hand");
	const sent = page.waitForRequest("/api/highlights/*");
	await dialog.getByRole("button", { name: "Save" }).click();
	await sent;
	await page.keyboard.press("Escape");
	await expect(dialog).toHaveCount(0);
	fail();
	await expect(box).toHaveValue("Written by hand");
	await expect(dialog.getByRole("alert")).toContainText("can't be reached");

	// Cancel drops it.
	const again = page.waitForRequest("/api/highlights/*");
	await dialog.getByRole("button", { name: "Save" }).click();
	await again;
	await dialog.getByRole("button", { name: "Cancel" }).click();
	fail();
	await expect(page.getByText("Feedora can't be reached.")).toBeVisible();
	await expect(dialog).toHaveCount(0);
});
