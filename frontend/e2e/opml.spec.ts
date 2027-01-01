// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import type { ImportSummary, Source } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { serveStatus } from "./status";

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

const SUMMARY: ImportSummary = {
	added: [source(1, "Le Monde"), source(2, "Hacker News")],
	skipped: 1,
	failed: [
		{
			url: "https://gone.example.com/feed?token=••••",
			code: "source_unreachable",
			detail: "English detail",
			site: null,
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

async function pickFile(
	page: Page,
	contents: string,
	encoding: BufferEncoding = "utf8",
) {
	const chooser = page.waitForEvent("filechooser");
	await page.getByRole("button", { name: "Import OPML" }).click();
	await (await chooser).setFiles({
		name: "subscriptions.opml",
		mimeType: "text/x-opml",
		buffer: Buffer.from(contents, encoding),
	});
}

test("the first launch imports an OPML file", async ({ page }) => {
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
	await expectAccessibleInBothSchemes(page);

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

test("Settings imports and exports OPML", async ({ page }) => {
	await serveImport(page, { json: { ...SUMMARY, failed: [] } }, [
		source(1, "Le Monde"),
	]);
	await page.goto("/settings#sources");
	const group = page.getByRole("region", { name: "Import and export" });
	await expect(group).toContainText("with any password or token");
	await expect(
		group.getByRole("link", { name: "Export OPML" }),
	).toHaveAttribute("href", "/api/opml");

	let categoryReads = 0;
	page.on("request", (request) => {
		if (new URL(request.url()).pathname === "/api/categories") categoryReads++;
	});
	await pickFile(page, OPML);
	const summary = page.getByRole("dialog", { name: "OPML imported" });
	await expect(summary.getByRole("definition")).toHaveText(["2", "1", "0"]);
	await expect(summary.getByRole("listitem")).toHaveCount(0);
	// The file's folders may have made categories.
	await expect.poll(() => categoryReads).toBeGreaterThan(0);
});

test("the button shows that an import is running", async ({ page }) => {
	await serveImport(page, { json: SUMMARY });
	let answer = () => {};
	const held = new Promise<void>((resolve) => {
		answer = resolve;
	});
	await page.route("/api/opml", async (route) => {
		await held;
		await route.fallback();
	});
	await page.goto("/settings#sources");
	const button = page.getByRole("button", { name: "Import OPML" });
	await expect(button).toHaveCSS("animation-name", "none");
	await pickFile(page, OPML);
	await expect(button).toHaveCSS("animation-name", /working/);
	answer();
	await expect(
		page.getByRole("dialog", { name: "OPML imported" }),
	).toBeVisible();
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

test("a file in an older encoding keeps its accents, or is refused", async ({
	page,
}) => {
	const sent = await serveImport(page, { json: SUMMARY });
	await page.goto("/settings#sources");
	const latin = OPML.replace('"1.0"?', '"1.0" encoding="ISO-8859-1"?').replace(
		"Le Monde",
		"Télérama",
	);
	await pickFile(page, latin, "latin1");
	const summary = page.getByRole("dialog", { name: "OPML imported" });
	await expect(summary).toBeVisible();
	expect(sent).toEqual([latin]);
	await summary.getByRole("button", { name: "Close" }).click();

	await pickFile(page, latin.replace("ISO-8859-1", "UTF-8"), "latin1");
	await expect(page.getByText("Save it as UTF-8")).toBeVisible();
	expect(sent).toHaveLength(1);
});
