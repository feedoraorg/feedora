import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import type { Source, SourceChange } from "../src/lib/apiTypes";
import { settled } from "./settled";
import { serveStatus } from "./status";

// The app targets WCAG 2.2 AA.
const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

const DAY = 24 * 60 * 60 * 1000;

function source(fields: Partial<Source> = {}): Source {
	return {
		id: 2,
		kind: "rss",
		url: "https://***@feedora.example.com/feed?token=***",
		title: "Le Monde",
		feed_title: "Le Monde - Actualités",
		custom_title: "Le Monde",
		text_from: "page",
		status: "active",
		unread: 0,
		error_since: null,
		last_error: null,
		last_new_at: new Date(Date.now() - 3 * DAY - 60_000).toISOString(),
		icon_url: null,
		...fields,
	};
}

/** Serves the source and answers its changes as the backend does; records
    the requests. */
async function serveSource(page: Page, initial: Source) {
	let current = initial;
	let deleted = false;
	const sources = () => (deleted ? [] : [current]);
	const requests: string[] = [];
	const changes: SourceChange[] = [];
	await serveStatus(page, {}, sources());
	await page.route("/api/sources", (route) =>
		route.fulfill({ json: sources() }),
	);
	await page.route("/api/sources/2", (route) => {
		const method = route.request().method();
		requests.push(method);
		if (method === "DELETE") {
			deleted = true;
			return route.fulfill({ status: 204 });
		}
		const change: SourceChange = route.request().postDataJSON();
		changes.push(change);
		current = {
			...current,
			...(change.custom_title !== undefined && {
				custom_title: change.custom_title || null,
				title: change.custom_title || current.feed_title,
			}),
			...(change.text_from && { text_from: change.text_from }),
			...(change.paused !== undefined && {
				status: change.paused ? "paused" : "active",
			}),
		};
		return route.fulfill({ json: current });
	});
	await page.route("/api/sources/2/fetch", (route) => {
		requests.push("fetch");
		return route.fulfill({ status: 204 });
	});
	await page.route("/api/sources/2/delete-preview", (route) =>
		route.fulfill({ json: { articles: 312, starred: 4 } }),
	);
	return { requests, changes };
}

async function openDetails(page: Page) {
	await page.goto("/source/2");
	await page.getByRole("button", { name: "Source details" }).click();
	return page.getByRole("dialog", { name: "Source details" });
}

for (const colorScheme of ["light", "dark"] as const) {
	test(`source details have no accessibility violations (${colorScheme})`, async ({
		page,
	}) => {
		await page.emulateMedia({ colorScheme });
		await serveSource(page, source());
		const dialog = await openDetails(page);
		await expect(dialog).toContainText("Last new article: 3 days ago");
		await page.evaluate(() => document.fonts.ready);
		await settled(page);
		const results = await new AxeBuilder({ page })
			.withTags(WCAG_TAGS)
			.analyze();
		expect(results.violations).toEqual([]);
	});
}

test("source details rename, choose the article text and pause", async ({
	page,
}) => {
	const { changes } = await serveSource(page, source());
	const dialog = await openDetails(page);
	await expect(dialog).toContainText(
		"https://***@feedora.example.com/feed?token=***",
	);

	const name = dialog.getByRole("textbox", { name: "Name" });
	await expect(name).toHaveValue("Le Monde");
	await name.fill("  Monde  ");
	await name.press("Enter");
	// Leaving the field at once, before the answer, saves nothing more.
	await name.blur();
	await expect(page.getByRole("heading", { level: 1 })).toHaveText("Monde");

	await dialog.getByRole("radio", { name: "Feed" }).click();
	await expect(dialog.getByRole("radio", { name: "Feed" })).toBeChecked();

	await dialog.getByRole("button", { name: "Pause" }).click();
	await expect(dialog).toContainText("Paused: not fetched");
	await expect(
		dialog.getByRole("button", { name: "Fetch now" }),
	).toBeDisabled();
	await dialog.getByRole("button", { name: "Resume" }).click();
	await expect(dialog.getByRole("button", { name: "Fetch now" })).toBeEnabled();

	// Clearing the name returns to the feed's.
	await name.fill("");
	await name.blur();
	await expect(page.getByRole("heading", { level: 1 })).toHaveText(
		"Le Monde - Actualités",
	);
	expect(changes).toEqual([
		{ custom_title: "Monde" },
		{ text_from: "feed" },
		{ paused: true },
		{ paused: false },
		{ custom_title: "" },
	]);
	await dialog.getByRole("button", { name: "Done" }).click();
	await expect(dialog).toBeHidden();
});

test("a name typed when the dialog closes is saved", async ({ page }) => {
	const { changes } = await serveSource(page, source());
	const dialog = await openDetails(page);
	await dialog.getByRole("textbox", { name: "Name" }).fill("Monde");
	await page.keyboard.press("Escape");
	await expect(dialog).toBeHidden();
	await expect(page.getByRole("heading", { level: 1 })).toHaveText("Monde");
	expect(changes).toEqual([{ custom_title: "Monde" }]);
});

test("Fetch now asks for the source and says so", async ({ page }) => {
	const { requests } = await serveSource(page, source());
	const dialog = await openDetails(page);
	await dialog.getByRole("button", { name: "Fetch now" }).click();
	await expect(
		page.getByText("Checking Le Monde for new articles."),
	).toBeVisible();
	expect(requests).toEqual(["fetch"]);
});

test("a gone source can't be paused or fetched", async ({ page }) => {
	await serveSource(page, source({ status: "gone" }));
	const dialog = await openDetails(page);
	await expect(
		dialog.getByRole("button", { name: "Fetch now" }),
	).toBeDisabled();
	await expect(dialog.getByRole("button", { name: "Pause" })).toHaveCount(0);
});

test("Delete says what goes, then opens the stream", async ({ page }) => {
	const { requests } = await serveSource(page, source());
	const dialog = await openDetails(page);
	await dialog.getByRole("button", { name: "Delete" }).click();
	const confirm = page.getByRole("alertdialog", { name: "Delete Le Monde?" });
	await expect(confirm).toContainText("312 articles, 4 starred");
	await confirm.getByRole("button", { name: "Cancel" }).click();
	await expect(confirm).toBeHidden();
	await expect(dialog).toBeVisible();
	expect(requests).toEqual([]);

	await dialog.getByRole("button", { name: "Delete" }).click();
	await confirm.getByRole("button", { name: "Delete" }).click();
	await expect(page).toHaveURL("/");
	await expect(page.getByText("Deleted Le Monde.")).toBeVisible();
	expect(requests).toEqual(["DELETE"]);
});
