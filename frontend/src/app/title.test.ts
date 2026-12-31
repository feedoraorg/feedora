// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import type { Source, Status } from "../lib/apiTypes";
import { documentTitle, unreadCount, viewName } from "./title";

const source: Source = {
	id: 2,
	kind: "rss",
	url: "https://feedora.example.com/feed",
	title: "Security",
	feed_title: "Security",
	custom_title: null,
	text_from: "page",
	status: "active",
	unread: 5,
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

const status: Status = {
	version: "0.1.0",
	time_zone: "UTC",
	time_zone_from_env: false,
	unread: {
		stream: 12,
		today: 4,
		sources: [{ id: 2, count: 5 }],
		saved: [{ id: 2, count: 7 }],
		topics: [{ id: 2, count: 9 }],
		categories: [],
		trends: [{ id: 3, count: 6 }],
	},
	starred: 3,
	picked: 0,
	highlights: 0,
	unread_digests: 0,
	trending: 0,
	newest: null,
	new: null,
	new_unread: null,
	jobs: [],
	secret_changed_at: null,
	topic_suggestions: null,
	embedding_model_changed: false,
	low_disk_free: null,
	browser: "absent",
	writing_digest: null,
};

test("the title shows the view's unread count, hidden at 0", () => {
	expect(documentTitle("Stream", 12)).toBe("(12) Stream · Feedora");
	expect(documentTitle("Stream", 0)).toBe("Stream · Feedora");
	expect(documentTitle(null, 12)).toBe("Feedora");
});

test("a source, saved search or topic view is named once they load", () => {
	const route = { view: "source", id: 2, itemId: null } as const;
	expect(viewName(route, [source])).toBe("Security");
	expect(viewName(route)).toBeNull();
	expect(viewName({ ...route, id: 3 }, [source])).toBeNull();
	expect(viewName({ view: "starred", itemId: 4 })).toBe("Starred");
	expect(viewName({ view: "today", itemId: null })).toBe("Today");
	const saved = { id: 2, name: "Rust", query: "rust", source_id: null };
	expect(viewName({ view: "saved", id: 2, itemId: null }, [], [saved])).toBe(
		"Rust",
	);
	expect(viewName({ view: "saved", id: 2, itemId: null })).toBeNull();
	const topic = { id: 4, name: "Kernel", description: "", keywords: "" };
	expect(viewName({ view: "topic", id: 4, itemId: 1 }, [], [], [topic])).toBe(
		"Kernel",
	);
	expect(viewName({ view: "topic", id: 4, itemId: null })).toBeNull();
	expect(viewName({ view: "settings", section: "" })).toBe("Settings");
});

test("a trend's list is named once its name loads, and counts its unread", () => {
	const route = { view: "trend", id: 3, itemId: null } as const;
	expect(viewName(route)).toBeNull();
	expect(
		viewName(route, [], [], [], undefined, [], "Cloudflare leaves Belgium"),
	).toBe("Cloudflare leaves Belgium");
	expect(viewName({ view: "trending" })).toBe("Trending");
	expect(unreadCount(route, status)).toBe(6);
	expect(unreadCount({ ...route, id: 4 }, status)).toBe(0);
});

test("More like this is named after its article once it loads", () => {
	const route = { view: "similar", id: 3, itemId: null } as const;
	expect(viewName(route, [], [], [], "Linux 6.18")).toBe("Like: Linux 6.18");
	expect(viewName(route)).toBeNull();
});

test("a search is named after its query", () => {
	expect(viewName({ view: "search", q: " rust ", itemId: null })).toBe(
		"“rust”",
	);
	expect(viewName({ view: "search", q: "", itemId: null })).toBe("Search");
});

test("Saved pages is named in the interface language until renamed", () => {
	const pages = {
		...source,
		id: 5,
		kind: "pages",
		title: "Saved pages",
		custom_title: null,
	} as const;
	const route = { view: "source", id: 5, itemId: null } as const;
	expect(viewName(route, [pages])).toBe("Saved pages");
	expect(
		viewName(route, [{ ...pages, title: "Later", custom_title: "Later" }]),
	).toBe("Later");
});

test("stream, sources, saved searches and topics count their unread articles, other views none", () => {
	expect(unreadCount({ view: "stream", itemId: null }, status)).toBe(12);
	expect(unreadCount({ view: "today", itemId: 3 }, status)).toBe(4);
	expect(unreadCount({ view: "source", id: 2, itemId: 1 }, status)).toBe(5);
	expect(unreadCount({ view: "source", id: 3, itemId: null }, status)).toBe(0);
	expect(unreadCount({ view: "saved", id: 2, itemId: null }, status)).toBe(7);
	expect(unreadCount({ view: "topic", id: 2, itemId: null }, status)).toBe(9);
	// An article's id, not a topic's.
	expect(unreadCount({ view: "similar", id: 2, itemId: null }, status)).toBe(0);
	expect(unreadCount({ view: "starred", itemId: null }, status)).toBe(0);
	expect(unreadCount({ view: "stream", itemId: null })).toBe(0);
});
