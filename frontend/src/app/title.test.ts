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
	unread: { stream: 12, sources: [{ id: 2, count: 5 }], saved: [] },
	starred: 3,
	newest: null,
	new: null,
	jobs: [],
};

test("the title shows the view's unread count, hidden at 0", () => {
	expect(documentTitle("Stream", 12)).toBe("(12) Stream · Feedora");
	expect(documentTitle("Stream", 0)).toBe("Stream · Feedora");
	expect(documentTitle(null, 12)).toBe("Feedora");
});

test("a source view is named after the source once the sources load", () => {
	const route = { view: "source", id: 2, itemId: null } as const;
	expect(viewName(route, [source])).toBe("Security");
	expect(viewName(route)).toBeNull();
	expect(viewName({ ...route, id: 3 }, [source])).toBeNull();
	expect(viewName({ view: "starred", itemId: 4 })).toBe("Starred");
	expect(viewName({ view: "settings", section: "" })).toBe("Settings");
});

test("stream and sources count their unread articles, other views none", () => {
	expect(unreadCount({ view: "stream", itemId: null }, status)).toBe(12);
	expect(unreadCount({ view: "source", id: 2, itemId: 1 }, status)).toBe(5);
	expect(unreadCount({ view: "source", id: 3, itemId: null }, status)).toBe(0);
	expect(unreadCount({ view: "starred", itemId: null }, status)).toBe(0);
	expect(unreadCount({ view: "stream", itemId: null })).toBe(0);
});
