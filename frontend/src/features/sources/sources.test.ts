import { expect, test } from "vitest";
import { hasMessage } from "../../lib/i18n";
import {
	deleteSummary,
	failingDays,
	isListed,
	lastNewLabel,
	sourceState,
	WARNING_AFTER,
} from "./sources";

const now = Date.parse("2026-11-02T12:00:00Z");
const ago = (ms: number) => new Date(now - ms).toISOString();

test("a source failing for 3 days shows a warning, not before", () => {
	const failing = (since: string | null) =>
		sourceState({ status: "active", error_since: since }, now);
	expect(failing(null)).toBeNull();
	expect(failing(ago(WARNING_AFTER - 1000))).toBeNull();
	expect(failing(ago(WARNING_AFTER))).toBe("failing");
});

test("paused and gone sources show their status, failing or not", () => {
	for (const status of ["paused", "gone"] as const) {
		expect(sourceState({ status, error_since: null }, now)).toBe(status);
		expect(sourceState({ status, error_since: ago(WARNING_AFTER) }, now)).toBe(
			status,
		);
	}
});

test("Saved pages is listed only while it holds an article", () => {
	expect(isListed({ kind: "pages", last_new_at: null })).toBe(false);
	expect(isListed({ kind: "pages", last_new_at: ago(1000) })).toBe(true);
	// A feed is listed before its first article too.
	expect(isListed({ kind: "rss", last_new_at: null })).toBe(true);
});

// The problems of /api/sources/preview and /api/sources (sources/routes.py).
test.each([
	"unsupported_url",
	"no_feed_found",
	"source_unreachable",
	"source_refused",
	"source_exists",
	"several_feeds",
])("adding a source shows %s in the app's words", (code) => {
	expect(hasMessage(`error.${code}`)).toBe(true);
});

test("a source says how many days ago it brought a new article", () => {
	const day = 24 * 60 * 60 * 1000;
	expect(lastNewLabel(null, now)).toBe("No articles yet");
	expect(lastNewLabel(ago(day - 1000), now)).toBe("Last new article: today");
	expect(lastNewLabel(ago(day), now)).toBe("Last new article: 1 day ago");
	expect(lastNewLabel(ago(12 * day + 5000), now)).toBe(
		"Last new article: 12 days ago",
	);
});

test("the delete confirmation says what goes", () => {
	expect(deleteSummary({ articles: 312, starred: 4 })).toBe(
		"This also deletes the articles found only in this source: 312 articles, 4 starred. Articles also in another source stay.",
	);
	expect(deleteSummary({ articles: 1, starred: 0 })).toBe(
		"This also deletes the articles found only in this source: 1 article. Articles also in another source stay.",
	);
	expect(deleteSummary({ articles: 0, starred: 0 })).toBe(
		"No article is found only in this source, so no article is deleted.",
	);
});

test("a failing source counts the whole days since its first failure", () => {
	const day = 24 * 60 * 60 * 1000;
	expect(failingDays({ error_since: null }, now)).toBe(0);
	expect(failingDays({ error_since: ago(4 * day - 1000) }, now)).toBe(3);
	expect(failingDays({ error_since: ago(4 * day) }, now)).toBe(4);
});
