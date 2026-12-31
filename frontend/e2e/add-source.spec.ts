// SPDX-License-Identifier: AGPL-3.0-only

import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import type {
	ItemRow,
	Preview,
	Source,
	SourcePreview,
} from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { settled } from "./settled";
import { serveStatus } from "./status";

// The app targets WCAG 2.2 AA.
const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

const FEED = "https://feedora.example.com/feed.xml";

const PREVIEW: SourcePreview = {
	kind: "rss",
	url: FEED,
	// Long, as many feed titles are.
	title: "Le Monde.fr - Actualités et Infos en France et dans le monde",
	icon_url: null,
	default_icon: "rss",
	headlines: [1, 2, 3, 4, 5].map((n) => ({
		title: `Headline ${n}`,
		url: `https://feedora.example.com/${n}`,
		published_at: null,
	})),
};

function source(id: number, title: string, url = FEED): Source {
	return {
		id,
		kind: "rss",
		url,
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
		text_choice: true,
		category_id: null,
		in_stream: true,
		auto_summaries: false,
		turned_off: false,
		login_refused: false,
	};
}

function problem(status: number, code: string, site?: string) {
	return {
		status,
		contentType: "application/problem+json",
		body: JSON.stringify({
			status,
			code,
			title: "",
			detail: "English detail",
			site,
		}),
	};
}

/** Serves `sources`, the previews from `preview` and adds to `sources`;
    records the URLs previewed and added. */
async function serveSources(
	page: Page,
	sources: Source[],
	preview: (url: string) => Preview | ReturnType<typeof problem>,
	fields: Partial<Source> = {},
) {
	const previewed: string[] = [];
	const added: string[] = [];
	await serveStatus(page, {}, sources);
	await page.route("/api/sources", (route) => {
		if (route.request().method() !== "POST") {
			return route.fulfill({ json: sources });
		}
		const { url } = route.request().postDataJSON();
		added.push(url);
		const created = {
			...source(sources.length + 1, "Le Monde", url),
			...fields,
		};
		sources.push(created);
		return route.fulfill({ status: 201, json: created });
	});
	await page.route("/api/sources/preview", (route) => {
		const { url } = route.request().postDataJSON();
		previewed.push(url);
		const answer = preview(url);
		return "source" in answer
			? route.fulfill({ json: answer })
			: route.fulfill(answer);
	});
	return { previewed, added };
}

const found = (): Preview => ({ source: PREVIEW, feeds: [] });

async function paste(page: Page, url: string) {
	await page.getByRole("textbox", { name: "Address" }).fill(url);
	await page.getByRole("button", { name: "Preview" }).click();
}

test("the first launch adds the first sources", async ({ page }) => {
	const { previewed, added } = await serveSources(page, [], found);
	await page.goto("/");
	await expect(
		page.getByRole("heading", { name: "Add your first sources" }),
	).toBeVisible();
	// Add comes once a feed is found.
	await expect(
		page.getByRole("button", { name: "Add", exact: true }),
	).toHaveCount(0);

	await paste(page, "  feedora.example.com  ");
	const preview = page.getByRole("region", { name: "Preview" });
	await expect(preview).toContainText("Le Monde");
	await expect(preview).toContainText("RSS feed");
	await expect(preview.getByRole("listitem")).toHaveText(
		PREVIEW.headlines.map((h) => h.title),
	);
	expect(previewed).toEqual(["feedora.example.com"]);
	await expectAccessibleInBothSchemes(page);

	await page.getByRole("button", { name: "Add", exact: true }).click();
	// The feed found is added, and the form is empty for the next one.
	await expect(
		page.getByRole("region", { name: "Added" }).getByRole("listitem"),
	).toHaveText(["Le Monde"]);
	expect(added).toEqual([FEED]);
	await expect(page.getByRole("textbox", { name: "Address" })).toHaveValue("");
	await expect(preview).toBeHidden();

	await page.getByRole("button", { name: "Start reading" }).click();
	await expect(page.getByRole("heading", { name: "Stream" })).toBeVisible();
});

test("a page with several feeds offers them to pick from", async ({ page }) => {
	const other = "https://feedora.example.com/comments.xml";
	const { previewed, added } = await serveSources(page, [], (url) =>
		url === "https://feedora.example.com/"
			? {
					source: null,
					feeds: [
						{ url: FEED, title: "Articles" },
						{ url: other, title: null },
					],
				}
			: found(),
	);
	await page.goto("/");
	await paste(page, "https://feedora.example.com/");
	const feeds = page.getByRole("radiogroup", {
		name: "This page has several feeds",
	});
	// A feed without a title shows its address.
	await expect(feeds.getByRole("radio")).toHaveCount(2);
	await expect(feeds.getByText(other)).toBeVisible();
	await expect(
		page.getByRole("button", { name: "Add", exact: true }),
	).toBeDisabled();

	await feeds.getByText("Articles").click();
	await expect(page.getByRole("region", { name: "Preview" })).toContainText(
		"Le Monde",
	);
	expect(previewed).toEqual(["https://feedora.example.com/", FEED]);
	await page.getByRole("button", { name: "Add", exact: true }).click();
	await expect(page.getByRole("region", { name: "Added" })).toBeVisible();
	expect(added).toEqual([FEED]);
});

test("a refused address shows why, in the app's words", async ({ page }) => {
	await serveSources(page, [], (url) =>
		url.includes("x.com")
			? problem(422, "unsupported_url", "x")
			: problem(409, "source_exists"),
	);
	await page.goto("/");
	const field = page.getByRole("textbox", { name: "Address" });

	await paste(page, "https://x.com/name/status/1");
	await expect(field).toHaveAttribute("aria-invalid", "true");
	await expect(field).toBeFocused();
	await expect(
		page.getByText(
			"This address isn't supported. Add an account, not a single post.",
		),
	).toBeVisible();
	await expect(page.getByText("English detail")).toBeHidden();

	await paste(page, FEED);
	await expect(
		page.getByText("This is already one of your sources."),
	).toBeVisible();

	// Editing the address clears the error.
	await field.fill("https://feedora.example.com/other");
	await expect(field).not.toHaveAttribute("aria-invalid", "true");
});

for (const height of [200, 256, 320])
	test(`on a screen ${height} px high, the whole dialog scrolls`, async ({
		page,
	}) => {
		await serveSources(page, [source(1, "Le Monde", FEED)], () =>
			problem(409, "source_exists"),
		);
		await page.setViewportSize({ width: 568, height });
		await page.goto("/sources");
		await page
			.getByRole("main")
			.getByRole("button", { name: "Add source" })
			.click();
		const dialog = page.getByRole("dialog", { name: "Add a source" });
		const address = dialog.getByRole("textbox", { name: "Address" });
		const preview = dialog.getByRole("button", { name: "Preview" });
		await address.fill("bad!");
		await preview.press("Enter");
		await expect(address).toHaveAttribute("aria-invalid", "true");
		// Sent, the field in error shows whole over its message.
		await expect(address).toBeInViewport({ ratio: 0.99 });
		// Each in turn shows whole, not cut by the dialog's edge, the steps too,
		// above the actions rather than under them.
		const steps = dialog.getByRole("list").first();
		const last = async () => {
			const box = await steps.boundingBox();
			return (box?.y ?? 0) + (box?.height ?? 0);
		};
		expect(await last()).toBeLessThan((await preview.boundingBox())?.y ?? 0);
		for (const control of [address, preview]) {
			await control.focus();
			await expect(control).toBeInViewport({ ratio: 0.99 });
		}
	});

test("a discussion's address offers to save its post, not to find a feed", async ({
	page,
}) => {
	await serveSources(page, [], () => problem(422, "discussion_thread"));
	await page.goto("/");

	await paste(page, "https://www.reddit.com/r/selfhosted/comments/abc/x/");
	await expect(
		page
			.getByText(
				"This is a discussion, not a feed: save its post as an article.",
			)
			.first(),
	).toBeVisible();
	await expect(
		page.getByRole("button", { name: "Save as article" }),
	).toBeVisible();
	await expect(page.getByRole("button", { name: /Find with AI/ })).toBeHidden();
	await expect(
		page.getByRole("textbox", { name: "Address" }),
	).not.toHaveAttribute("aria-invalid", "true");
});

test("Add source in the sidebar adds one and opens it", async ({
	page,
	isMobile,
}) => {
	const { added } = await serveSources(page, [source(1, "Hacker News")], found);
	await page.goto("/");
	await expect(page.getByRole("heading", { name: "Stream" })).toBeVisible();
	if (isMobile) {
		await page.getByRole("button", { name: "Show sidebar" }).click();
	}
	await page.getByRole("button", { name: "Add source" }).click();
	const dialog = page.getByRole("dialog", { name: "Add a source" });
	await expect(dialog.getByRole("textbox", { name: "Address" })).toBeFocused();

	await paste(page, FEED);
	await expect(dialog.getByRole("region", { name: "Preview" })).toBeVisible();
	// A long title is cut: the dialog never scrolls sideways, on a phone too.
	const overflows = await dialog.evaluate(
		(element) => element.scrollWidth > element.clientWidth,
	);
	expect(overflows).toBe(false);
	await settled(page);
	const results = await new AxeBuilder({ page }).withTags(WCAG_TAGS).analyze();
	expect(results.violations).toEqual([]);

	await dialog.getByRole("button", { name: "Add", exact: true }).click();
	await expect(dialog).toBeHidden();
	expect(added).toEqual([FEED]);
	await expect(page).toHaveURL("/source/2");
	await expect(page.getByRole("heading", { name: "Le Monde" })).toBeVisible();

	// Cancel closes the dialog without adding.
	if (isMobile) {
		await page.getByRole("button", { name: "Show sidebar" }).click();
	}
	await page.getByRole("button", { name: "Add source" }).click();
	await dialog.getByRole("button", { name: "Cancel" }).click();
	await expect(dialog).toBeHidden();
	expect(added).toEqual([FEED]);
});

test("sources added one after another take one Back step, then Stream", async ({
	page,
	isMobile,
}) => {
	await serveSources(page, [source(1, "Hacker News")], found);
	await page.goto("/");
	await expect(page.getByRole("heading", { name: "Stream" })).toBeVisible();
	const dialog = page.getByRole("dialog", { name: "Add a source" });
	for (const n of [1, 2]) {
		if (isMobile) {
			await page.getByRole("button", { name: "Show sidebar" }).click();
		}
		await page.getByRole("button", { name: "Add source" }).click();
		await paste(page, `${FEED}?${n}`);
		await dialog.getByRole("button", { name: "Add", exact: true }).click();
		await expect(page).toHaveURL(`/source/${n + 1}`);
	}

	await page.goBack();
	await expect(page).toHaveURL("/");
	await expect(page.getByRole("heading", { name: "Stream" })).toBeVisible();
	await page.goBack();
	await expect(page).toHaveURL("about:blank");
});

test("Back closes Add source, then the drawer, and never opens them again", async ({
	page,
	isMobile,
}) => {
	await serveSources(page, [source(1, "Hacker News")], found);
	await page.goto("/starred");
	await page.goto("/");
	await expect(page.getByRole("heading", { name: "Stream" })).toBeVisible();
	const drawer = page.getByRole("dialog", { name: "Sources and views" });
	const dialog = page.getByRole("dialog", { name: "Add a source" });
	const openDialog = async () => {
		if (isMobile) {
			await page.getByRole("button", { name: "Show sidebar" }).click();
			await expect(drawer).toBeVisible();
		}
		await page.getByRole("button", { name: "Add source" }).click();
		await expect(dialog).toBeVisible();
	};

	await openDialog();
	await page.goBack();
	await expect(dialog).toBeHidden();
	await expect(page).toHaveURL("/");
	if (isMobile) {
		await expect(drawer).toBeVisible();
		await page.goBack();
		await expect(drawer).toBeHidden();
		await expect(page).toHaveURL("/");
	}

	// Closed by Cancel or Escape, nothing is left for Back to open again.
	await openDialog();
	await dialog.getByRole("button", { name: "Cancel" }).click();
	await expect(dialog).toBeHidden();
	// Back on Add source the moment the dialog is gone, not a frame later,
	// so that a key pressed at once, as Escape, reaches the drawer.
	expect(
		await page.evaluate(() => document.activeElement?.ariaLabel ?? null),
	).toBe("Add source");
	if (isMobile) {
		await page.keyboard.press("Escape");
		await expect(drawer).toBeHidden();
	}
	await page.goBack();
	await expect(page).toHaveURL("/starred");
	await page.goForward();
	await expect(page).toHaveURL("/");
	await expect(dialog).toBeHidden();
	await expect(drawer).toBeHidden();
});

test("a feed that fails to preview can be picked again", async ({ page }) => {
	let failures = 1;
	await serveSources(page, [], (url) => {
		if (url === "https://feedora.example.com/") {
			return { source: null, feeds: [{ url: FEED, title: "Articles" }] };
		}
		return failures-- > 0 ? problem(502, "source_unreachable") : found();
	});
	await page.goto("/");
	await paste(page, "https://feedora.example.com/");
	const feed = page.getByRole("radio", { name: "Articles" });
	await page.getByText("Articles", { exact: true }).click();
	await expect(page.getByRole("alert")).toHaveText(
		"This address couldn't be reached. Check it and try again.",
	);
	await expect(feed).not.toBeChecked();

	await page.getByText("Articles", { exact: true }).click();
	await expect(page.getByRole("region", { name: "Preview" })).toBeVisible();
	await expect(page.getByRole("alert")).toBeHidden();
});

test("adding a source says when its code can't load", async ({ page }) => {
	await page.route(/\/assets\/(AddSourceForm|FirstSources)-/, (route) =>
		route.abort(),
	);
	await serveSources(page, [], found);
	await page.goto("/");
	// The first launch's page keeps its header.
	await expect(page.getByText("This page couldn't load.")).toBeVisible();
	await expect(
		page.getByRole("heading", { name: "Add your first sources" }),
	).toBeVisible();
});

test("a source added from the sidebar ends the first launch", async ({
	page,
	isMobile,
}) => {
	await serveSources(page, [], found);
	await page.goto("/");
	await expect(
		page.getByRole("heading", { name: "Add your first sources" }),
	).toBeVisible();
	if (isMobile) {
		await page.getByRole("button", { name: "Show sidebar" }).click();
	}
	await page.getByRole("button", { name: "Add source" }).click();
	const dialog = page.getByRole("dialog", { name: "Add a source" });
	await dialog.getByRole("textbox", { name: "Address" }).fill(FEED);
	await dialog.getByRole("button", { name: "Preview" }).click();
	await dialog.getByRole("button", { name: "Add", exact: true }).click();
	await expect(page).toHaveURL("/source/1");

	// Back to the stream within the app, which keeps its state.
	if (isMobile) {
		await page.getByRole("button", { name: "Show sidebar" }).click();
	}
	await page.getByRole("link", { name: "Stream" }).click();
	await expect(page.getByRole("heading", { name: "Stream" })).toBeVisible();
});

test("a source just added shows its first articles once fetched", async ({
	page,
	isMobile,
}) => {
	const sources = [source(1, "Hacker News")];
	await serveSources(page, sources, found, { fetched: false });
	const rows: ItemRow[] = [];
	await page.route(
		(url) => url.pathname === "/api/items",
		(route) =>
			route.fulfill({ json: { items: rows, next_cursor: null, newest: null } }),
	);
	await page.goto("/");
	if (isMobile) {
		await page.getByRole("button", { name: "Show sidebar" }).click();
	}
	await page.getByRole("button", { name: "Add source" }).click();
	await paste(page, FEED);
	await page.getByRole("button", { name: "Add", exact: true }).click();
	await expect(page).toHaveURL("/source/2");
	const list = page.getByRole("region", { name: "Articles" });
	// Its first fetch hasn't run yet: not "All caught up".
	await expect(list).toContainText("Getting the first articles…");
	await expect(list).not.toContainText("All caught up");

	// The fetch loop imports them; the list shows them without a refresh.
	rows.push({
		id: 1,
		title: "Headline 1",
		url: "https://feedora.example.com/1",
		sources: [{ id: 2, title: "Le Monde" }],
		published_at: null,
		first_seen_at: new Date().toISOString(),
		listed_at: new Date().toISOString(),
		read: false,
		starred: false,
		picked: false,
		label: null,
		story_others: 0,
		picture: null,
	});
	sources[1] = { ...(sources[1] as Source), fetched: true };
	await expect(list.getByRole("link", { name: /Headline 1/ })).toBeVisible();
});

test("a mail folder previews as one and is added with its password", async ({
	page,
}) => {
	const folder = "imaps://me%40example.com:app-pass@imap.example.com/News";
	const shown = "imaps://***@imap.example.com/News";
	const mail: Preview = {
		source: {
			...PREVIEW,
			kind: "mail",
			url: folder,
			title: "News",
			default_icon: "mail",
			headlines: PREVIEW.headlines.map((h, n) => ({
				...h,
				url: `mid:issue-${n}@news.example.com`,
			})),
		},
		feeds: [],
	};
	const { added } = await serveSources(page, [], () => mail, {
		kind: "mail",
		url: shown,
		title: "News",
		text_choice: false,
	});
	await page.goto("/");

	await paste(page, folder);
	const preview = page.getByRole("region", { name: "Preview" });
	await expect(preview).toContainText("News");
	await expect(preview).toContainText("Mail folder");
	await expect(preview.locator("svg").first()).toBeVisible();
	await expectAccessibleInBothSchemes(page);

	await page.getByRole("button", { name: "Add", exact: true }).click();
	expect(added).toEqual([folder]);
	await expect(
		page.getByRole("region", { name: "Added" }).getByRole("listitem"),
	).toHaveText(["News"]);
});

test("a refused mail password is said under the address, not as a page without a feed", async ({
	page,
}) => {
	await serveSources(page, [], () => problem(422, "mail_login_refused"));
	await page.goto("/");

	await paste(page, "imaps://me%40example.com:wrong@imap.example.com/News");
	await expect(
		page.getByText(/refused the user name or password\. Gmail/),
	).toBeVisible();
	await expect(page.getByText("This page has no feed.")).toHaveCount(0);
	await expect(
		page.getByRole("button", { name: "Save as article" }),
	).toHaveCount(0);
	await expectAccessibleInBothSchemes(page);
});
