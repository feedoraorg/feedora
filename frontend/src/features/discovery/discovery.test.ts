// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import { hasMessage } from "../../lib/i18n";
import { contentLine, foundLine, undatedLine } from "./discovery";

test("says what the rules found on the page", () => {
	expect(foundLine({ count: 24, fields: [], has_next: false }, "en")).toBe(
		"24 articles on this page",
	);
	expect(
		foundLine({ count: 1200, fields: ["date"], has_next: true }, "en"),
	).toBe("1,200 articles on this page, with dates · more pages");
	expect(
		foundLine(
			{ count: 3, fields: ["date", "author", "summary"], has_next: false },
			"en",
		),
	).toBe("3 articles on this page, with dates, authors, and summaries");
});

test("warns that an undated list's articles all arrive as new", () => {
	expect(undatedLine({ count: 57, fields: ["summary"] }, "en")).toBe(
		"No dates: all 57 articles will arrive as new.",
	);
	expect(undatedLine({ count: 1, fields: [] }, "en")).toBe(
		"No dates: its article will arrive as new.",
	);
	expect(undatedLine({ count: 24, fields: ["date"] }, "en")).toBeNull();
});

test("says what the articles will contain, a paywall first", () => {
	const sample = (content: "page" | "none" | "paywall") => ({
		title: "A",
		url: "https://e.example/a",
		content,
		length: null,
	});
	expect(contentLine([sample("page"), sample("paywall")])).toBe(
		"Subscriber articles: the site gives only part of them",
	);
	expect(contentLine([sample("none"), sample("page")])).toBe(
		"Full article text",
	);
	expect(contentLine([sample("none")])).toBe("Title only");
	expect(contentLine([])).toBe("Title only");
});

// The problems of /api/sources/discover (sources/discovery_routes.py).
test.each([
	"unsupported_url",
	"source_unreachable",
	"not_a_page",
	"page_too_large",
	"page_needs_browser",
	"needs_sign_in",
	"source_refused",
	"feed_discovery_unusable",
	"feed_discovery_busy",
	"feed_discovery_interrupted",
	"invalid_name",
	"invalid_rules",
	"source_exists",
	"browser_unreachable",
])("an analysis shows %s in the app's words", (code) => {
	expect(hasMessage(`error.${code}`)).toBe(true);
});
