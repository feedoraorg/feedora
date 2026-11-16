import { expect, type Page, test } from "@playwright/test";
import type { Item, SavedSearch, Status, Topic } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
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
	sources: [
		{ id: 1, title: "Le Monde", comments_url: null, comments_site: null },
	],
	text: "Le noyau consomme moins.",
	content_from: "page",
	text_removed: false,
	page_blocked: null,
	has_feed_text: false,
	lang: "fr",
	expected_seconds: 10,
	read: true,
	starred: false,
	feedback: null,
	summary: null,
	has_discussion: false,
	discussion_summary: null,
	story: [],
};

/** Serves the topics and a saved search, Kernel and Rust each counted 3
    unread and, after the list's marker, 2 new; records the list's queries. */
async function serveTopics(page: Page, topics: Topic[]) {
	const counts = (count: number): Status["unread"] => ({
		stream: 3,
		sources: [],
		saved: [{ id: SAVED.id, count }],
		topics: topics.length ? [{ id: KERNEL.id, count }] : [],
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
				read: false,
				starred: false,
				label: null,
				more_sources: 0,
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
		page.getByRole("button", { name: /Mark all as read/ }),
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
	// Between Starred and Saved searches.
	await expect(sidebar.getByRole("heading")).toHaveText([
		"Topics",
		"Saved searches",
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
		"Topics",
		"Saved searches",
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
	await page.getByRole("button", { name: "Edit topic" }).click();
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
		["PATCH", { name: "Kernel", description: "", keywords: "Linux" }],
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
	await page.getByRole("button", { name: "Edit topic" }).click();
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
	await serveSave(page, topics, () => ({
		status: 404,
		json: { code: "not_found", detail: "This topic doesn't exist." },
	}));
	await page.goto(`/topic/${KERNEL.id}`);
	await page.getByRole("button", { name: "Edit topic" }).click();
	const dialog = page.getByRole("dialog", { name: "Edit topic" });
	await dialog.getByRole("button", { name: "Save" }).click();
	await expect(dialog).toBeHidden();
	await expect(page).toHaveURL("/");
	await expect(
		page.getByText("Couldn't save: this topic was deleted."),
	).toBeVisible();
});
