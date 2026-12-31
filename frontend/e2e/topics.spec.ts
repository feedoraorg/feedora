// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import type {
	Item,
	ItemTopic,
	SavedSearch,
	Status,
	Topic,
} from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { listAction } from "./listActions";
import { isStatus, serveStatus, status } from "./status";

function topic(id: number, name: string): Topic {
	return { id, name, description: "", keywords: "" };
}

const KERNEL = topic(
	4,
	"Kernel scheduling, memory management and file systems",
);
// Alphabetical, as the API sends them.
const TOPICS = [topic(7, "Climate"), KERNEL];

const SAVED: SavedSearch = {
	id: 5,
	name: "Rust",
	query: "rust",
	source_id: null,
};

const ARTICLE: Item = {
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
	text: "Le noyau consomme moins.",
	content_from: "page",
	text_removed: false,
	page_blocked: null,
	has_feed_text: false,
	own_text: false,
	media: null,
	lang: "fr",
	expected_seconds: 10,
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

/** Serves the topics and a saved search, Kernel and Rust each counted 3
    unread and, after the list's marker, 2 new; records the list's queries. */
async function serveTopics(page: Page, topics: Topic[]) {
	const counts = (count: number): Status["unread"] => ({
		stream: 3,
		today: 0,
		sources: [],
		saved: [{ id: SAVED.id, count }],
		topics: topics.length ? [{ id: KERNEL.id, count }] : [],
		categories: [],
		trends: [],
	});
	await serveStatus(page, {}, [], {
		items: [
			{
				id: ARTICLE.id,
				title: ARTICLE.title,
				url: ARTICLE.url,
				sources: [{ id: 1, title: "Le Monde" }],
				published_at: null,
				first_seen_at: new Date().toISOString(),
				listed_at: new Date().toISOString(),
				read: false,
				starred: false,
				picked: false,
				label: null,
				story_others: 0,
				picture: null,
			},
		],
		next_cursor: null,
		newest: "newest-1",
	});
	await page.route(isStatus, (route) => {
		const since = new URL(route.request().url()).searchParams.has("since");
		return route.fulfill({
			json: status({ unread: counts(3), new: since ? counts(2) : null }),
		});
	});
	await page.route("/api/topics", (route) => route.fulfill({ json: topics }));
	await page.route("/api/saved-searches", (route) =>
		route.fulfill({ json: [SAVED] }),
	);
	await page.route(/\/api\/items\/1$/, (route) =>
		route.fulfill({ json: ARTICLE }),
	);
	const lists: string[] = [];
	page.on("request", (request) => {
		const url = new URL(request.url());
		if (url.pathname === "/api/items") lists.push(url.search);
	});
	return lists;
}

async function showSidebar(page: Page, isMobile: boolean) {
	if (isMobile)
		await page.getByRole("button", { name: "Show sidebar" }).click();
	return page.getByRole("navigation", { name: "Sources and views" });
}

test("a topic is a list view in the sidebar", async ({ page, isMobile }) => {
	await page.clock.install();
	const lists = await serveTopics(page, TOPICS);
	await page.goto(`/topic/${KERNEL.id}`);
	await expect(page.getByRole("heading", { name: KERNEL.name })).toBeVisible();
	await expect(page).toHaveTitle(`(3) ${KERNEL.name} · Feedora`);
	// The controls of any list.
	await expect(page.getByRole("radio", { name: "Unread" })).toBeChecked();
	await expect(
		page
			.getByRole("region", { name: "Articles" })
			.getByRole("button", { name: "List actions" }),
	).toBeVisible();
	await expect
		.poll(() => lists)
		.toContain(`?view=topic&id=${KERNEL.id}&unread=true`);
	// The next poll counts the arrivals after the list's marker.
	await page.clock.runFor(60_000);
	await expect(page.getByRole("status", { name: "New articles" })).toHaveText(
		"2 newRefresh",
	);

	const sidebar = await showSidebar(page, isMobile);
	// After Saved searches, before Sources.
	await expect(sidebar.getByRole("heading")).toHaveText([
		"Saved searches",
		"Topics",
		"Sources",
	]);
	const links = sidebar.getByRole("link", { name: /Climate|Kernel/ });
	await expect(links).toHaveText(["Climate", `${KERNEL.name}3`]);
	const kernel = links.nth(1);
	await expect(kernel).toHaveAttribute("aria-current", "page");
	// One line: the long name ends in "…", with its full name on hover.
	await expect(kernel.getByTitle(KERNEL.name)).toHaveCSS(
		"text-overflow",
		"ellipsis",
	);
	const name = await kernel.getByTitle(KERNEL.name).boundingBox();
	expect(name?.height).toBeLessThan(30);

	await expectAccessibleInBothSchemes(page, { screenshot: "topic" });
});

for (const [path, name] of [
	[`/topic/${KERNEL.id}`, KERNEL.name],
	[`/saved/${SAVED.id}`, SAVED.name],
]) {
	test(`an article opened in ${path} counts the view's unread left`, async ({
		page,
	}) => {
		await page.clock.install();
		await serveTopics(page, TOPICS);
		await page.goto(`${path}/item/1`);
		const reader = page.getByRole("region", { name: "Article", exact: true });
		await expect(reader.getByRole("heading", { level: 2 })).toHaveText(
			ARTICLE.title,
		);
		// 3 unread, less the 2 that arrived after the list was loaded.
		await page.clock.runFor(60_000);
		await expect(reader.getByText("1 left")).toBeVisible();
		await expect(
			reader.getByText(`1 unread article left in ${name}`),
		).toBeAttached();
	});
}

test("with no topic, the group offers New topic", async ({
	page,
	isMobile,
}) => {
	await serveTopics(page, []);
	await page.goto("/");
	const sidebar = await showSidebar(page, isMobile);
	await expect(sidebar.getByRole("heading")).toHaveText([
		"Saved searches",
		"Topics",
		"Sources",
	]);
	await expect(
		sidebar.getByRole("button", { name: "New topic" }),
	).toBeVisible();
});

/** Answers saving a topic with `answer`, and records the requests. */
async function serveSave(
	page: Page,
	topics: Topic[],
	answer: (body: Partial<Topic>) => {
		status?: number;
		json: unknown;
	},
) {
	const saves: [string, unknown][] = [];
	await page.route(/\/api\/topics(\/\d+)?$/, (route) => {
		const request = route.request();
		if (request.method() === "GET") return route.fallback();
		const body = request.postDataJSON();
		saves.push([request.method(), body]);
		if (request.method() === "DELETE") {
			const id = Number(request.url().split("/").at(-1));
			topics.splice(
				topics.findIndex((t) => t.id === id),
				1,
			);
			return route.fulfill({ status: 204 });
		}
		const { status = 200, json } = answer(body);
		const saved = (json as { topic?: Topic }).topic;
		if (saved) {
			const at = topics.findIndex((t) => t.id === saved.id);
			topics.splice(at < 0 ? topics.length : at, at < 0 ? 0 : 1, saved);
		}
		return route.fulfill(
			status < 400
				? { status, json }
				: { status, contentType: "application/problem+json", json },
		);
	});
	return saves;
}

test("New topic saves a name, description and keywords, then opens it", async ({
	page,
	isMobile,
}) => {
	const topics: Topic[] = [];
	await serveTopics(page, topics);
	const climate = {
		id: 7,
		name: "Climate",
		description: "Global warming and how to curb it.",
		keywords: "CO2, IPCC",
	};
	const saves = await serveSave(page, topics, () => ({
		status: 201,
		json: { topic: climate, similar_to: null },
	}));
	await page.goto("/");
	const sidebar = await showSidebar(page, isMobile);
	await sidebar.getByRole("button", { name: "New topic" }).click();
	const dialog = page.getByRole("dialog", { name: "New topic" });
	await expect(dialog.getByRole("textbox", { name: "Name" })).toBeFocused();
	await expectAccessibleInBothSchemes(page, { screenshot: "new-topic" });

	await dialog.getByRole("textbox", { name: "Name" }).fill(climate.name);
	await dialog
		.getByRole("textbox", { name: "Description" })
		.fill(climate.description);
	await dialog
		.getByRole("textbox", { name: "Keywords" })
		.fill(climate.keywords);
	await dialog.getByRole("button", { name: "Save" }).click();
	await expect(page).toHaveURL("/topic/7");
	expect(saves).toEqual([
		[
			"POST",
			{
				name: climate.name,
				description: climate.description,
				keywords: climate.keywords,
				examples: [],
			},
		],
	]);
	await expect(page.getByRole("heading", { name: "Climate" })).toBeVisible();
	await expect(
		page.getByText(
			"Saved “Climate”: its articles are tagged in the background.",
		),
	).toBeVisible();
});

test("in a dialog taller than the screen, the focus stops above its buttons", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, "the keyboard");
	await page.setViewportSize({ width: 1280, height: 420 });
	await serveTopics(page, []);
	await page.goto("/");
	const sidebar = await showSidebar(page, isMobile);
	await sidebar.getByRole("button", { name: "New topic" }).click();
	const dialog = page.getByRole("dialog", { name: "New topic" });
	const keywords = dialog.getByRole("textbox", { name: "Keywords" });
	for (let i = 0; i < 10; i++) {
		if (await keywords.evaluate((box) => box === document.activeElement)) break;
		await page.keyboard.press("Tab");
	}
	await expect(keywords).toBeFocused();
	const box = await keywords.boundingBox();
	const cancel = await dialog
		.getByRole("button", { name: "Cancel" })
		.boundingBox();
	expect((box?.y ?? 0) + (box?.height ?? 0)).toBeLessThanOrEqual(
		cancel?.y ?? 0,
	);

	// Safari doesn't scroll to a field it takes for in view, behind the buttons.
	const bottom = await keywords.evaluate((box) => {
		(document.activeElement as HTMLElement).blur();
		for (
			let pane = box.parentElement;
			pane && pane !== document.body;
			pane = pane.parentElement
		)
			pane.scrollTop = 0;
		const press = { key: "Tab", bubbles: true };
		document.body.dispatchEvent(new KeyboardEvent("keydown", press));
		box.focus({ preventScroll: true });
		document.body.dispatchEvent(new KeyboardEvent("keyup", press));
		return box.getBoundingClientRect().bottom;
	});
	expect(bottom).toBeLessThanOrEqual(cancel?.y ?? 0);
});

test("New topic closed by Escape keeps its work for the next open; Cancel drops it", async ({
	page,
	isMobile,
}) => {
	await serveTopics(page, []);
	await page.route("/api/topics/preview", (route) =>
		route.fulfill({ json: matches(MATCHES) }),
	);
	await page.goto("/");
	const sidebar = await showSidebar(page, isMobile);
	const open = async () => {
		await sidebar.getByRole("button", { name: "New topic" }).click();
		return page.getByRole("dialog", { name: "New topic" });
	};
	let dialog = await open();
	await dialog.getByRole("textbox", { name: "Name" }).fill("Climate");
	await dialog
		.getByRole("textbox", { name: "Description" })
		.fill("Global warming.");
	const rows = dialog
		.getByRole("region", { name: "Preview" })
		.getByRole("button");
	await expect(rows).toHaveCount(3);
	await rows.nth(0).click();
	await expect(rows.nth(0).getByRole("img", { name: "Belongs" })).toBeVisible();
	await page.keyboard.press("Escape");
	await expect(dialog).toHaveCount(0);

	dialog = await open();
	await expect(dialog.getByRole("textbox", { name: "Name" })).toHaveValue(
		"Climate",
	);
	await expect(
		dialog.getByRole("textbox", { name: "Description" }),
	).toHaveValue("Global warming.");
	await expect(rows.nth(0).getByRole("img", { name: "Belongs" })).toBeVisible();
	await dialog.getByRole("button", { name: "Cancel" }).click();
	await expect(dialog).toHaveCount(0);

	dialog = await open();
	await expect(dialog.getByRole("textbox", { name: "Name" })).toHaveValue("");
	await dialog.getByRole("textbox", { name: "Name" }).fill("Climate");
	await expect(rows).toHaveCount(3);
	await expect(rows.nth(0).getByRole("img", { name: "Belongs" })).toHaveCount(
		0,
	);
});

test("Edit topic closed by Escape keeps its fields and marks for the next open", async ({
	page,
}) => {
	const topics = [...TOPICS];
	await serveTopics(page, topics);
	await page.route("/api/topics/preview", (route) =>
		route.fulfill({ json: matches(MATCHES) }),
	);
	const saves = await serveSave(page, topics, (body) => ({
		json: { topic: { ...KERNEL, ...body }, similar_to: null },
	}));
	await page.goto(`/topic/${KERNEL.id}`);
	const open = async () => {
		await listAction(page, "Edit topic");
		return page.getByRole("dialog", { name: "Edit topic" });
	};
	let dialog = await open();
	await dialog.getByRole("textbox", { name: "Keywords" }).fill("Linux");
	const rows = dialog
		.getByRole("region", { name: "Preview" })
		.getByRole("button");
	await expect(rows).toHaveCount(3);
	await rows.nth(0).click();
	await expect(rows.nth(0).getByRole("img", { name: "Belongs" })).toBeVisible();
	await page.keyboard.press("Escape");
	await expect(dialog).toHaveCount(0);

	dialog = await open();
	await expect(dialog.getByRole("textbox", { name: "Keywords" })).toHaveValue(
		"Linux",
	);
	await expect(rows).toHaveCount(3);
	await expect(rows.nth(0).getByRole("img", { name: "Belongs" })).toBeVisible();
	await dialog.getByRole("button", { name: "Save" }).click();
	await expect(dialog).toBeHidden();
	expect(saves).toEqual([
		[
			"PATCH",
			{
				keywords: "Linux",
				examples: [{ item_id: 11, belongs: true }],
			},
		],
	]);
});

test("a taken name is refused; a near duplicate saves with a warning", async ({
	page,
	isMobile,
}) => {
	const topics = [...TOPICS];
	await serveTopics(page, topics);
	let taken = true;
	await serveSave(page, topics, (body) =>
		taken
			? {
					status: 409,
					json: { code: "topic_name_taken", detail: "Name taken." },
				}
			: {
					status: 201,
					json: {
						topic: { id: 9, description: "", keywords: "", ...body },
						similar_to: { id: 7, name: "Climate" },
					},
				},
	);
	await page.goto("/topic/7");
	const sidebar = await showSidebar(page, isMobile);
	await sidebar.getByRole("button", { name: "New topic" }).click();
	const dialog = page.getByRole("dialog", { name: "New topic" });
	const name = dialog.getByRole("textbox", { name: "Name" });
	await name.fill("climate");
	await name.press("Enter");
	await expect(dialog).toContainText("Another topic has this name.");
	await expect(name).toHaveAttribute("aria-invalid", "true");

	taken = false;
	await name.fill("Global warming");
	await expect(name).not.toHaveAttribute("aria-invalid", "true");
	await name.press("Enter");
	await expect(page).toHaveURL("/topic/9");
	await expect(
		page.getByText(
			"Saved “Global warming”. It is very close to “Climate”, so both will tag much the same articles.",
		),
	).toBeVisible();
});

test("Edit changes a topic", async ({ page }) => {
	const topics = [...TOPICS];
	await serveTopics(page, topics);
	const saves = await serveSave(page, topics, (body) => ({
		json: { topic: { ...KERNEL, ...body }, similar_to: null },
	}));
	await page.goto(`/topic/${KERNEL.id}`);
	await listAction(page, "Edit topic");
	const dialog = page.getByRole("dialog", { name: "Edit topic" });
	await expect(dialog.getByRole("textbox", { name: "Name" })).toHaveValue(
		KERNEL.name,
	);
	await expectAccessibleInBothSchemes(page, { screenshot: "edit-topic" });
	await dialog.getByRole("textbox", { name: "Name" }).fill("Kernel");
	await dialog.getByRole("textbox", { name: "Keywords" }).fill("Linux");
	await dialog.getByRole("button", { name: "Save" }).click();
	await expect(dialog).toBeHidden();
	await expect(
		page.getByRole("heading", { name: "Kernel", exact: true }),
	).toBeVisible();
	expect(saves).toEqual([
		// Not the description, which another device may have changed.
		["PATCH", { name: "Kernel", keywords: "Linux", examples: [] }],
	]);
});

test("Delete asks first, keeps the articles, then opens the stream", async ({
	page,
	isMobile,
}) => {
	const topics = [...TOPICS];
	await serveTopics(page, topics);
	const saves = await serveSave(page, topics, () => ({ json: null }));
	await page.goto(`/topic/${KERNEL.id}`);
	await listAction(page, "Edit topic");
	await page.getByRole("button", { name: "Delete", exact: true }).click();
	const confirm = page.getByRole("alertdialog", {
		name: `Delete “${KERNEL.name}”?`,
	});
	await expect(confirm).toContainText("its articles stay");
	await expectAccessibleInBothSchemes(page, { screenshot: "delete-topic" });
	await confirm.getByRole("button", { name: "Delete topic" }).click();
	await expect(page).toHaveURL("/");
	await expect(page.getByText(`Deleted “${KERNEL.name}”.`)).toBeVisible();
	expect(saves).toEqual([["DELETE", null]]);
	const sidebar = await showSidebar(page, isMobile);
	await expect(sidebar.getByRole("link", { name: /Kernel/ })).toHaveCount(0);
	await expect(sidebar.getByRole("link", { name: "Climate" })).toBeVisible();
});

test("saving a topic deleted elsewhere says so and opens the stream", async ({
	page,
}) => {
	const topics = [...TOPICS];
	await serveTopics(page, topics);
	await serveSave(page, topics, () => {
		// Deleted in another tab.
		topics.splice(topics.indexOf(KERNEL), 1);
		return {
			status: 404,
			json: { code: "not_found", detail: "This topic doesn't exist." },
		};
	});
	await page.goto(`/topic/${KERNEL.id}`);
	await listAction(page, "Edit topic");
	const dialog = page.getByRole("dialog", { name: "Edit topic" });
	await dialog.getByRole("button", { name: "Save" }).click();
	await expect(dialog).toBeHidden();
	await expect(page).toHaveURL("/");
	await expect(
		page.getByText("Couldn't save: this topic was deleted."),
	).toBeVisible();
});

const MATCHES = [
	{
		id: 11,
		title: "Le Giec publie son rapport de synthèse",
		published_at: null,
		first_seen_at: new Date().toISOString(),
		listed_at: new Date().toISOString(),
		sources: [{ id: 1, title: "Le Monde" }],
		tagged: true,
	},
	{
		id: 12,
		title: "Heat pumps outsold gas boilers in Europe",
		published_at: null,
		first_seen_at: new Date().toISOString(),
		listed_at: new Date().toISOString(),
		sources: [{ id: 2, title: "LWN.net" }],
		tagged: true,
	},
	{
		id: 13,
		title: "A new climate model for the Alps",
		published_at: null,
		first_seen_at: new Date().toISOString(),
		listed_at: new Date().toISOString(),
		sources: [{ id: 1, title: "Le Monde" }],
		tagged: false,
	},
];

/** The preview's answer for these rows: 14 recent articles tagged. */
const matches = (rows: typeof MATCHES) => ({
	rows,
	tagged: 14,
	threshold: 0.15,
});

test("the preview lists the best matches; marks are saved as examples", async ({
	page,
	isMobile,
}) => {
	const topics: Topic[] = [];
	await serveTopics(page, topics);
	const drafts: unknown[] = [];
	await page.route("/api/topics/preview", (route) => {
		drafts.push(route.request().postDataJSON());
		return route.fulfill({ json: matches(MATCHES) });
	});
	const saves = await serveSave(page, topics, (body) => ({
		status: 201,
		json: {
			topic: { id: 7, description: "", keywords: "", ...body },
			similar_to: null,
		},
	}));
	await page.goto("/");
	const sidebar = await showSidebar(page, isMobile);
	await sidebar.getByRole("button", { name: "New topic" }).click();
	const dialog = page.getByRole("dialog", { name: "New topic" });
	const preview = dialog.getByRole("region", { name: "Preview" });
	await expect(preview).toContainText("Name the topic");
	await dialog
		.getByRole("textbox", { name: "Name" })
		.pressSequentially("Climate");
	const rows = preview.getByRole("button");
	await expect(rows).toHaveCount(3);
	// The preview follows once typing pauses, not each letter.
	expect(drafts).toEqual([
		{ name: "Climate", description: "", keywords: "", topic_id: null },
	]);
	// How many it would tag, and the line under the last row it would.
	await expect(preview).toContainText(
		"It would tag 14 articles of the last 30 days. Those above the line are tagged.",
	);
	await expect(rows.nth(1)).toHaveCSS("border-bottom-width", "2px");
	await expect(rows.nth(0)).toHaveCSS("border-bottom-width", "1px");

	// Neutral, then belongs, then doesn't belong, then neutral again.
	await rows.nth(0).click();
	await expect(rows.nth(0).getByRole("img", { name: "Belongs" })).toBeVisible();
	await rows.nth(1).click();
	await rows.nth(1).click();
	await expect(
		rows.nth(1).getByRole("img", { name: "Doesn't belong" }),
	).toBeVisible();
	await rows.nth(2).click();
	await rows.nth(2).click();
	await rows.nth(2).click();
	await expect(rows.nth(2).getByRole("img")).toHaveCount(0);
	await expectAccessibleInBothSchemes(page, { screenshot: "preview" });

	await dialog.getByRole("button", { name: "Save" }).click();
	await expect(page).toHaveURL("/topic/7");
	expect(saves).toEqual([
		[
			"POST",
			{
				name: "Climate",
				description: "",
				keywords: "",
				examples: [
					{ item_id: 11, belongs: true },
					{ item_id: 12, belongs: false },
				],
			},
		],
	]);
});

test("without the model, the preview says so and the topic still saves", async ({
	page,
	isMobile,
}) => {
	const topics: Topic[] = [];
	await serveTopics(page, topics);
	await page.route("/api/topics/preview", (route) =>
		route.fulfill({
			status: 409,
			contentType: "application/problem+json",
			json: { code: "model_not_ready", detail: "Not ready." },
		}),
	);
	await serveSave(page, topics, (body) => ({
		status: 201,
		json: {
			topic: { id: 7, description: "", keywords: "", ...body },
			similar_to: null,
		},
	}));
	await page.goto("/");
	const sidebar = await showSidebar(page, isMobile);
	await sidebar.getByRole("button", { name: "New topic" }).click();
	const dialog = page.getByRole("dialog", { name: "New topic" });
	await dialog.getByRole("textbox", { name: "Name" }).fill("Climate");
	await expect(dialog.getByRole("region", { name: "Preview" })).toContainText(
		"The preview needs the local AI model, which isn't ready yet.",
	);
	await dialog.getByRole("button", { name: "Save" }).click();
	await expect(page).toHaveURL("/topic/7");
});

test("marks on rows the preview no longer shows aren't saved", async ({
	page,
	isMobile,
}) => {
	const topics: Topic[] = [];
	await serveTopics(page, topics);
	await page.route("/api/topics/preview", (route) => {
		const { name } = route.request().postDataJSON();
		return route.fulfill({
			json: matches(name === "Climate" ? MATCHES : MATCHES.slice(1)),
		});
	});
	const saves = await serveSave(page, topics, (body) => ({
		status: 201,
		json: {
			topic: { id: 7, description: "", keywords: "", ...body },
			similar_to: null,
		},
	}));
	await page.goto("/");
	const sidebar = await showSidebar(page, isMobile);
	await sidebar.getByRole("button", { name: "New topic" }).click();
	const dialog = page.getByRole("dialog", { name: "New topic" });
	const name = dialog.getByRole("textbox", { name: "Name" });
	await name.fill("Climate");
	const rows = dialog
		.getByRole("region", { name: "Preview" })
		.getByRole("button");
	await expect(rows).toHaveCount(3);
	await rows.nth(0).click();
	await rows.nth(1).click();
	await name.fill("Climate change");
	await expect(rows).toHaveCount(2);
	await expect(rows.nth(0).getByRole("img", { name: "Belongs" })).toBeVisible();
	await dialog.getByRole("button", { name: "Save" }).click();
	await expect(page).toHaveURL("/topic/7");
	expect(saves).toEqual([
		[
			"POST",
			{
				name: "Climate change",
				description: "",
				keywords: "",
				examples: [{ item_id: 12, belongs: true }],
			},
		],
	]);
});

test("a marked article deleted meanwhile keeps the draft and says so", async ({
	page,
	isMobile,
}) => {
	const topics: Topic[] = [];
	await serveTopics(page, topics);
	let shown = MATCHES;
	await page.route("/api/topics/preview", (route) =>
		route.fulfill({ json: matches(shown) }),
	);
	await serveSave(page, topics, () => ({
		status: 404,
		json: { code: "not_found", detail: "This article doesn't exist." },
	}));
	await page.goto("/");
	const sidebar = await showSidebar(page, isMobile);
	await sidebar.getByRole("button", { name: "New topic" }).click();
	const dialog = page.getByRole("dialog", { name: "New topic" });
	await dialog.getByRole("textbox", { name: "Name" }).fill("Climate");
	const rows = dialog
		.getByRole("region", { name: "Preview" })
		.getByRole("button");
	await rows.nth(0).click();
	shown = MATCHES.slice(1);
	await dialog.getByRole("button", { name: "Save" }).click();
	await expect(
		page.getByText("Couldn't save: an article you marked was deleted."),
	).toBeVisible();
	await expect(dialog.getByRole("textbox", { name: "Name" })).toHaveValue(
		"Climate",
	);
	// The preview loads again without it.
	await expect(rows).toHaveCount(2);
	await expect(dialog.getByRole("img", { name: "Belongs" })).toHaveCount(0);
});

/** Serves the article with Kernel, tagged by the model, and answers its topic
    changes with `answer`; records them. */
async function serveArticleTopics(
	page: Page,
	answer: (topics: ItemTopic[]) => { status: number; json: unknown } = (
		topics,
	) => ({ status: 200, json: topics }),
) {
	await serveTopics(page, [...TOPICS]);
	let topics: ItemTopic[] = [
		{ id: KERNEL.id, name: KERNEL.name, by_user: false },
	];
	await page.route(/\/api\/items\/1$/, (route) =>
		route.fulfill({ json: { ...ARTICLE, topics } }),
	);
	const choices: unknown[] = [];
	await page.route(/\/api\/items\/1\/topics$/, (route) => {
		const choice = route.request().postDataJSON();
		choices.push(choice);
		const chosen = TOPICS.find((topic) => topic.id === choice.topic_id);
		// By name, as the server sorts them.
		const next = (
			choice.belongs
				? [
						...topics,
						{ id: choice.topic_id, name: chosen?.name ?? "", by_user: true },
					]
				: topics.filter((topic) => topic.id !== choice.topic_id)
		).sort((a, b) => a.name.localeCompare(b.name));
		const { status, json } = answer(next);
		if (status < 400) topics = next;
		return route.fulfill(
			status < 400
				? { status, json }
				: { status, contentType: "application/problem+json", json },
		);
	});
	return choices;
}

function articleOf(page: Page) {
	return page.getByRole("region", { name: "Article", exact: true });
}

test("the reader lists the article's topics; × removes one", async ({
	page,
}) => {
	const choices = await serveArticleTopics(page);
	await page.goto("/item/1");
	const topics = articleOf(page).getByRole("list", { name: "Topics" });
	await expect(topics).toContainText(KERNEL.name);
	await expectAccessibleInBothSchemes(page, { screenshot: "reader-topics" });
	await topics
		.getByRole("button", { name: `Remove the topic ${KERNEL.name}` })
		.click();
	await expect(topics.getByRole("listitem")).toHaveCount(0);
	expect(choices).toEqual([{ topic_id: KERNEL.id, belongs: false }]);
});

test("+ Topic opens a picker that checks the article's topics", async ({
	page,
}) => {
	const choices = await serveArticleTopics(page);
	await page.goto("/item/1");
	await articleOf(page).getByRole("button", { name: "Add a topic" }).click();
	const picker = page.getByRole("menu", { name: "Add a topic" });
	await expect(
		picker.getByRole("menuitemcheckbox", { name: KERNEL.name }),
	).toHaveAttribute("aria-checked", "true");
	const climate = picker.getByRole("menuitemcheckbox", { name: "Climate" });
	await expect(climate).toHaveAttribute("aria-checked", "false");
	await expectAccessibleInBothSchemes(page, { screenshot: "topic-picker" });
	await climate.click();
	await expect(climate).toHaveAttribute("aria-checked", "true");
	await page.keyboard.press("Escape");
	await expect(
		articleOf(page).getByRole("list", { name: "Topics" }).getByRole("listitem"),
	).toHaveText(["Climate", KERNEL.name]);
	expect(choices).toEqual([{ topic_id: 7, belongs: true }]);
});

test("a topic change the server refuses goes back, and says so", async ({
	page,
}) => {
	await serveArticleTopics(page, () => ({
		status: 500,
		json: { code: "internal_error", detail: "Internal error" },
	}));
	await page.goto("/item/1");
	const topics = articleOf(page).getByRole("list", { name: "Topics" });
	await topics
		.getByRole("button", { name: `Remove the topic ${KERNEL.name}` })
		.click();
	await expect(
		page.getByText("Couldn't change the article's topics."),
	).toBeVisible();
	await expect(topics).toContainText(KERNEL.name);
});

test("the picker opens on the article's topic from the keyboard, and gives focus back", async ({
	page,
}) => {
	await serveArticleTopics(page);
	await page.goto("/item/1");
	const add = articleOf(page).getByRole("button", { name: "Add a topic" });
	await expect(add).toHaveAttribute("aria-haspopup", "true");
	await add.focus();
	await page.keyboard.press("Enter");
	await expect(add).toHaveAttribute("aria-expanded", "true");
	await expect(
		page.getByRole("menuitemcheckbox", { name: KERNEL.name }),
	).toBeFocused();
	await page.keyboard.press("ArrowUp");
	await expect(
		page.getByRole("menuitemcheckbox", { name: "Climate" }),
	).toBeFocused();
	await page.keyboard.press("Escape");
	await expect(add).toBeFocused();
});

test("removing a topic with × keeps the focus in the topics", async ({
	page,
}) => {
	await serveArticleTopics(page);
	await page.goto("/item/1");
	const topics = articleOf(page).getByRole("list", { name: "Topics" });
	await topics
		.getByRole("button", { name: `Remove the topic ${KERNEL.name}` })
		.focus();
	await page.keyboard.press("Enter");
	await expect(topics.getByRole("listitem")).toHaveCount(0);
	await expect(
		articleOf(page).getByRole("button", { name: "Add a topic" }),
	).toBeFocused();
});

test("two refused changes in a row each undo only their own", async ({
	page,
}) => {
	const choices = await serveArticleTopics(page, () => ({
		status: 500,
		json: { code: "internal_error", detail: "Internal error" },
	}));
	// Both are chosen before the first answer comes.
	await page.route(/\/api\/items\/1\/topics$/, async (route) => {
		await new Promise((resolve) => setTimeout(resolve, 300));
		await route.fallback();
	});
	await page.goto("/item/1");
	await articleOf(page).getByRole("button", { name: "Add a topic" }).click();
	const picker = page.getByRole("menu", { name: "Add a topic" });
	await picker.getByRole("menuitemcheckbox", { name: "Climate" }).click();
	await picker.getByRole("menuitemcheckbox", { name: KERNEL.name }).click();
	await expect.poll(() => choices.length).toBe(2);
	await page.keyboard.press("Escape");
	await expect(
		articleOf(page).getByRole("list", { name: "Topics" }).getByRole("listitem"),
	).toHaveText([KERNEL.name]);
});

test("renaming a topic renames it on the open article", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, "The list and the article side by side");
	await serveArticleTopics(page);
	await page.goto("/topic/4/item/1");
	const topics = articleOf(page).getByRole("list", { name: "Topics" });
	await expect(topics).toContainText(KERNEL.name);
	await page.route(/\/api\/items\/1$/, (route) =>
		route.fulfill({
			json: {
				...ARTICLE,
				topics: [{ id: KERNEL.id, name: "Kernel", by_user: false }],
			},
		}),
	);
	await page.route(/\/api\/topics\/4$/, (route) =>
		route.fulfill({
			json: { topic: { ...KERNEL, name: "Kernel" }, similar_to: null },
		}),
	);
	await listAction(page, "Edit topic");
	const dialog = page.getByRole("dialog", { name: "Edit topic" });
	await dialog.getByRole("textbox", { name: "Name" }).fill("Kernel");
	await dialog.getByRole("button", { name: "Save" }).click();
	await expect(topics.getByRole("listitem")).toHaveText(["Kernel"]);
});
