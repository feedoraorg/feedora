// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import { hasMessage } from "../../lib/i18n";
import {
	deleteSummary,
	failingDays,
	isListed,
	isUnfetched,
	lastNewLabel,
	REFUSED_AFTER,
	signInUrl,
	sourceState,
	WARNING_AFTER,
} from "./sources";

const now = Date.parse("2026-11-02T12:00:00Z");
const ago = (ms: number) => new Date(now - ms).toISOString();

test("a source failing for 3 days shows a warning, not before", () => {
	const failing = (since: string | null, login_refused = false) =>
		sourceState(
			{
				status: "active",
				error_since: since,
				rules: null,
				turned_off: false,
				login_refused,
			},
			now,
		);
	expect(failing(null)).toBeNull();
	expect(failing(ago(WARNING_AFTER - 1000))).toBeNull();
	expect(failing(ago(WARNING_AFTER))).toBe("failing");
	// A password a mail server refuses is said the same day.
	expect(failing(ago(REFUSED_AFTER - 1000), true)).toBeNull();
	expect(failing(ago(REFUSED_AFTER), true)).toBe("failing");
});

test("paused and gone sources show their status, failing or not", () => {
	for (const status of ["paused", "gone"] as const) {
		expect(
			sourceState(
				{
					status,
					error_since: null,
					rules: null,
					turned_off: false,
					login_refused: false,
				},
				now,
			),
		).toBe(status);
		expect(
			sourceState(
				{
					status,
					error_since: ago(WARNING_AFTER),
					rules: null,
					turned_off: false,
					login_refused: false,
				},
				now,
			),
		).toBe(status);
	}
});

test("a page that changed says so, unless the source says more", () => {
	const rules = (
		changed_since: string | null,
		signed_out: string | null = null,
	) => ({
		model: "m",
		written_at: ago(0),
		changed_since,
		finds_fewer: false,
		via_browser: signed_out !== null,
		signed_out_since: signed_out,
	});
	const state = (
		status: "active" | "paused",
		error_since: string | null,
		changed: string | null,
	) =>
		sourceState(
			{
				status,
				error_since,
				rules: rules(changed),
				turned_off: false,
				login_refused: false,
			},
			now,
		);
	expect(state("active", null, null)).toBeNull();
	expect(state("active", null, ago(1000))).toBe("changed");
	expect(state("active", ago(WARNING_AFTER), ago(1000))).toBe("failing");
	expect(state("paused", null, ago(1000))).toBe("paused");
	// Signed out of a site read through the browser: before a page change.
	expect(
		sourceState(
			{
				status: "active",
				error_since: null,
				rules: rules(ago(9), ago(5)),
				turned_off: false,
				login_refused: false,
			},
			now,
		),
	).toBe("signedOut");
	expect(
		sourceState(
			{
				status: "active",
				error_since: ago(WARNING_AFTER),
				rules: rules(null, ago(5)),
				turned_off: false,
				login_refused: false,
			},
			now,
		),
	).toBe("failing");
	expect(isUnfetched("changed") && isUnfetched("failing")).toBe(true);
	expect(isUnfetched("signedOut")).toBe(true);
	expect(isUnfetched("paused") || isUnfetched(null)).toBe(false);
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
	"discussion_thread",
	"source_unreachable",
	"mail_login_refused",
	"mail_no_folder",
	"source_refused",
	"source_exists",
	"several_feeds",
])("adding a source shows %s in the app's words", (code) => {
	expect(hasMessage(`error.${code}`)).toBe(true);
});

test("a source says how many calendar days ago it brought a new article", () => {
	const label = (then: string | null, at: string, zone = "Europe/Paris") =>
		lastNewLabel(then, Date.parse(at), zone).replace("Last new article: ", "");
	expect(label(null, "2026-11-03T12:00:00Z")).toBe("No articles yet");
	expect(label("2026-11-03T06:00:00Z", "2026-11-03T12:00:00Z")).toBe("today");
	// 45 minutes before, but the day before there.
	expect(label("2026-03-28T22:30:00Z", "2026-03-28T23:15:00Z")).toBe(
		"1 day ago",
	);
	expect(label("2026-03-28T22:30:00Z", "2026-03-28T23:15:00Z", "UTC")).toBe(
		"today",
	);
	// One day of 25 hours, then one of 23.
	expect(label("2026-10-24T22:10:00Z", "2026-10-25T22:30:00Z")).toBe("today");
	expect(label("2026-03-28T12:00:00Z", "2026-03-30T10:00:00Z")).toBe(
		"2 days ago",
	);
	expect(label("2026-12-31T22:00:00Z", "2027-01-12T12:00:00Z")).toBe(
		"12 days ago",
	);
	// A clock ahead of the server's.
	expect(label("2026-11-04T12:00:00Z", "2026-11-03T12:00:00Z")).toBe("today");
});

test("the delete confirmation says what goes", () => {
	const only = { highlights: 0, searches: [], feeds: 0 };
	expect(deleteSummary({ articles: 312, starred: 4, ...only }, "en")).toBe(
		"This also deletes the articles found only in this source: 312 articles, 4 starred. Articles also in another source stay.",
	);
	expect(deleteSummary({ articles: 1, starred: 0, ...only }, "en")).toBe(
		"This also deletes the articles found only in this source: 1 article. Articles also in another source stay.",
	);
	expect(deleteSummary({ articles: 0, starred: 0, ...only }, "en")).toBe(
		"No article is found only in this source, so no article is deleted.",
	);
	expect(
		deleteSummary(
			{
				articles: 0,
				starred: 0,
				highlights: 3,
				searches: ["Rail", "Rust"],
				feeds: 2,
			},
			"en",
		),
	).toBe(
		"No article is found only in this source, so no article is deleted. Highlights that go with them, notes included: 3. The saved searches of this source alone are deleted too: Rail and Rust. Published feeds that stop: 2.",
	);
});

test("a failing source counts the whole days since its first failure", () => {
	const day = 24 * 60 * 60 * 1000;
	expect(failingDays({ error_since: null }, now)).toBe(0);
	expect(failingDays({ error_since: ago(4 * day - 1000) }, now)).toBe(3);
	expect(failingDays({ error_since: ago(4 * day) }, now)).toBe(4);
});

test("Sign in opens the source's page, or its site's home behind a password", () => {
	expect(signInUrl("https://www.reddit.com/r/selfhosted/")).toBe(
		"https://www.reddit.com/r/selfhosted/",
	);
	expect(signInUrl("https://***@news.example.com/latest")).toBe(
		"https://news.example.com/",
	);
});

test("a source of a site turned off says so first, and brings nothing", () => {
	for (const status of ["active", "paused", "gone"] as const) {
		expect(
			sourceState(
				{
					status,
					error_since: ago(WARNING_AFTER),
					rules: null,
					turned_off: true,
					login_refused: false,
				},
				now,
			),
		).toBe("turnedOff");
	}
	expect(isUnfetched("turnedOff")).toBe(true);
});
