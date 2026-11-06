import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import type { ImportSummary, Source } from "../src/lib/apiTypes";
import { settled } from "./settled";
import { serveStatus } from "./status";

// The app targets WCAG 2.2 AA.
const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

const OPML = `<?xml version="1.0"?>
<opml version="2.0"><body>
<outline text="Le Monde" xmlUrl="https://feedora.example.com/feed.xml"/>
</body></opml>`;

function source(id: number, title: string): Source {
	return {
		id,
		kind: "rss",
		url: `https://feedora.example.com/${id}.xml`,
		title,
		feed_title: title,
		custom_title: null,
		text_from: "page",
		status: "active",
		unread: 0,
		error_since: null,
		last_error: null,
		last_new_at: null,
		icon_url: null,
	};
}

const SUMMARY: ImportSummary = {
	added: [source(1, "Le Monde"), source(2, "Hacker News")],
	skipped: 1,
	failed: [
		{
			url: "https://gone.example.com/feed?token=••••",
			code: "source_unreachable",
			detail: "English detail",
		},
	],
};

/** Answers the import with `answer` and records the files sent. */
async function serveImport(
	page: Page,
	answer: { status?: number; json: unknown },
	sources: Source[] = [],
) {
	const sent: string[] = [];
	await serveStatus(page, {}, sources);
	await page.route("/api/opml", (route) => {
		sent.push(route.request().postDataJSON().opml);
		return route.fulfill({
			...answer,
			contentType: answer.status ? "application/problem+json" : undefined,
		});
	});
	return sent;
}

async function pickFile(page: Page, contents: string) {
	const chooser = page.waitForEvent("filechooser");
	await page.getByRole("button", { name: "Import OPML" }).click();
	await (await chooser).setFiles({
		name: "subscriptions.opml",
		mimeType: "text/x-opml",
		buffer: Buffer.from(contents),
	});
}

for (const colorScheme of ["light", "dark"] as const) {
	test(`the first launch imports an OPML file (${colorScheme})`, async ({
		page,
	}) => {
		await page.emulateMedia({ colorScheme });
		const sent = await serveImport(page, { json: SUMMARY });
		await page.goto("/");
		await expect(
			page.getByRole("heading", { name: "Add your first sources" }),
		).toBeVisible();

		await pickFile(page, OPML);
		const summary = page.getByRole("dialog", { name: "OPML imported" });
		await expect(summary).toBeVisible();
		expect(sent).toEqual([OPML]);
		await expect(summary.getByRole("definition")).toHaveText(["2", "1", "1"]);
		await expect(summary.getByRole("listitem")).toHaveText([
			"https://gone.example.com/feed?token=••••" +
				"This address couldn't be reached. Check it and try again.",
		]);
		await page.evaluate(() => document.fonts.ready);
		// The dialog fades in, which blends its colors until it ends.
		await settled(page);
		const results = await new AxeBuilder({ page })
			.withTags(WCAG_TAGS)
			.analyze();
		expect(results.violations).toEqual([]);

		await summary.getByRole("button", { name: "Close" }).click();
		await expect(summary).toBeHidden();
		// The sources imported show as added, with the way on to the stream.
		const added = page.getByRole("region", { name: "Added" });
		await expect(added.getByRole("listitem")).toHaveText([
			"Le Monde",
			"Hacker News",
		]);
		await expect(
			added.getByRole("button", { name: "Start reading" }),
		).toBeVisible();
	});
}

test("Settings imports and exports OPML", async ({ page }) => {
	await serveImport(page, { json: { ...SUMMARY, failed: [] } }, [
		source(1, "Le Monde"),
	]);
	await page.goto("/settings#sources");
	const group = page.getByRole("region", { name: "OPML" });
	await expect(group).toContainText("with any password or token");
	await expect(
		group.getByRole("link", { name: "Export OPML" }),
	).toHaveAttribute("href", "/api/opml");

	await pickFile(page, OPML);
	const summary = page.getByRole("dialog", { name: "OPML imported" });
	await expect(summary.getByRole("definition")).toHaveText(["2", "1", "0"]);
	await expect(summary.getByRole("listitem")).toHaveCount(0);
});

test("a file that isn't OPML is refused with a toast", async ({ page }) => {
	await serveImport(page, {
		status: 422,
		json: { status: 422, code: "not_opml", title: "", detail: "English" },
	});
	await page.goto("/settings#sources");
	await pickFile(page, "<html></html>");
	await expect(page.getByText("This file isn't an OPML file.")).toBeVisible();
	await expect(page.getByRole("dialog")).toBeHidden();
});
