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
	icon_url: null,
};

const status: Status = {
	version: "0.1.0",
	time_zone: "UTC",
	unread: {
		stream: 12,
		sources: [{ id: 2, count: 5 }],
		saved: [{ id: 2, count: 7 }],
		topics: [],
	},
	starred: 3,
	newest: null,
	new: null,
	jobs: [],
	secret_changed_at: null,
	embedding_model_changed: false,
};

test("the title shows the view's unread count, hidden at 0", () => {
	expect(documentTitle("Stream", 12)).toBe("(12) Stream · Feedora");
	expect(documentTitle("Stream", 0)).toBe("Stream · Feedora");
	expect(documentTitle(null, 12)).toBe("Feedora");
});

test("a source or saved search view is named once they load", () => {
	const route = { view: "source", id: 2, itemId: null } as const;
	expect(viewName(route, [source])).toBe("Security");
	expect(viewName(route)).toBeNull();
	expect(viewName({ ...route, id: 3 }, [source])).toBeNull();
	expect(viewName({ view: "starred", itemId: 4 })).toBe("Starred");
	const saved = { id: 2, name: "Rust", query: "rust", source_id: null };
	expect(viewName({ view: "saved", id: 2, itemId: null }, [], [saved])).toBe(
		"Rust",
	);
	expect(viewName({ view: "saved", id: 2, itemId: null })).toBeNull();
	expect(viewName({ view: "settings", section: "" })).toBe("Settings");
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

test("stream, sources and saved searches count their unread articles, other views none", () => {
	expect(unreadCount({ view: "stream", itemId: null }, status)).toBe(12);
	expect(unreadCount({ view: "source", id: 2, itemId: 1 }, status)).toBe(5);
	expect(unreadCount({ view: "source", id: 3, itemId: null }, status)).toBe(0);
	expect(unreadCount({ view: "saved", id: 2, itemId: null }, status)).toBe(7);
	expect(unreadCount({ view: "starred", itemId: null }, status)).toBe(0);
	expect(unreadCount({ view: "stream", itemId: null })).toBe(0);
});
