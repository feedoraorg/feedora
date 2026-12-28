// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import type { Status } from "../../lib/apiTypes";
import {
	barHidden,
	discussions,
	isWebUrl,
	neighbors,
	textNote,
	unreadLeft,
} from "./reader";

test("notes texts that aren't the full article", () => {
	const note = (
		content_from: Parameters<typeof textNote>[0]["content_from"],
		expected_seconds = 120,
		text_removed = false,
		page_blocked: Parameters<typeof textNote>[0]["page_blocked"] = null,
		own_text = false,
	) =>
		textNote({
			content_from,
			expected_seconds,
			text_removed,
			page_blocked,
			own_text,
		});
	expect(note(null)).toBe("pending");
	expect(note("none", 0)).toBe("titleOnly");
	// The card of the page a Hacker News post links to says it.
	const unread = {
		content_from: "none",
		expected_seconds: 0,
		text_removed: false,
		page_blocked: null,
		own_text: false,
	} as const;
	const post = { author: "ada", posted_at: null, text: null };
	expect(
		textNote({ ...unread, hacker_news: { ...post, link: "unreadable" } }),
	).toBeNull();
	expect(textNote({ ...unread, hacker_news: { ...post, link: null } })).toBe(
		"titleOnly",
	);
	expect(note("pdf", 0)).toBe("pdf");
	expect(note("fallback")).toBe("shortened");
	expect(note("page")).toBeNull();
	expect(note("feed")).toBeNull();
	expect(note("page", 14)).toBe("shortened");
	expect(note("feed", 15)).toBeNull();
	expect(note("page", 0, true)).toBe("removed");
	// The page's reason says why a text is short: it replaces "Shortened"
	// alone, and a whole text gets no note.
	expect(note("page", 14, false, "paywall")).toBe("paywall");
	expect(note("page", 120, false, "paywall")).toBeNull();
	expect(note("fallback", 120, false, "challenge")).toBe("challenge");
	expect(note("none", 0, false, "region")).toBe("titleOnly");
	expect(note("feed", 14, false, "paywall")).toBe("shortened");
	expect(note("feed", 120, false, "paywall")).toBeNull();
	expect(note("page", 0, true, "paywall")).toBe("removed");
	// An email, a post or a video's description is whole however short.
	expect(note("feed", 14, false, null, true)).toBeNull();
	expect(note("fallback", 14, false, null, true)).toBe("shortened");
});

test("the discussion is the first web page an appearance links to", () => {
	const source = (
		title: string,
		comments_url: string | null,
		comments_site: string | null = null,
	) => ({ id: 1, title, comments_url, comments_site });
	expect(discussions({ sources: [source("Blog", null)] })).toEqual([]);
	expect(
		discussions({
			sources: [
				source("Blog", null),
				source("Bad", "javascript:alert(1)"),
				source(
					"Ask HN",
					"https://news.ycombinator.com/item?id=1",
					"Hacker News",
				),
			],
		}),
	).toEqual([
		{
			url: "https://news.ycombinator.com/item?id=1",
			site: "Hacker News",
		},
	]);
	// A comments link on no site Feedora knows is named after its source.
	expect(
		discussions({
			sources: [source("Blog", "https://blog.example.com/1#comments")],
		}),
	).toEqual([{ url: "https://blog.example.com/1#comments", site: "Blog" }]);
	// One link per site, in the order of the sources.
	expect(
		discussions({
			sources: [
				source("Lobsters", "https://lobste.rs/s/abc", "Lobsters"),
				source("HN", "https://news.ycombinator.com/item?id=2", "Hacker News"),
				source(
					"Front page",
					"https://news.ycombinator.com/item?id=3",
					"Hacker News",
				),
				source(
					"r/programming",
					"https://www.reddit.com/comments/x1/",
					"Reddit",
				),
			],
		}).map((thread) => thread.site),
	).toEqual(["Lobsters", "Hacker News", "Reddit"]);
});

test("only http(s) URLs are web pages", () => {
	expect(isWebUrl("https://example.com/")).toBe(true);
	expect(isWebUrl("HTTP://example.com/")).toBe(true);
	expect(isWebUrl("javascript:alert(1)")).toBe(false);
	expect(isWebUrl("mailto:a@example.com")).toBe(false);
});

test("finds the articles around the open one", () => {
	const list = [4, 7, 9].map((id) => ({ id, title: `T${id}` }));
	const [a, b, c] = list;
	expect(neighbors(list, 7)).toEqual({ previous: a, next: c });
	expect(neighbors(list, 4)).toEqual({ previous: null, next: b });
	expect(neighbors(list, 9)).toEqual({ previous: b, next: null });
	expect(neighbors(list, 5)).toEqual({ previous: null, next: null });
	expect(neighbors([], 5)).toEqual({ previous: null, next: null });
});

test("the bottom bar hides on reading on and shows on scrolling back", () => {
	expect(barHidden(false, 40, false)).toBe(true);
	expect(barHidden(true, -40, false)).toBe(false);
	// A finger's jitter keeps it as it is.
	expect(barHidden(true, -3, false)).toBe(true);
	expect(barHidden(false, 3, false)).toBe(false);
	// At the end of the article it shows.
	expect(barHidden(true, 40, true)).toBe(false);
});

test("counts the unread articles left in the view, less the new ones", () => {
	const status = {
		unread: { stream: 12, sources: [{ id: 2, count: 4 }] },
		new: { stream: 3, sources: [{ id: 2, count: 4 }] },
	} as Status;
	expect(unreadLeft({ view: "stream", itemId: 1 }, status)).toBe(9);
	// Every unread article of the source arrived after its list loaded.
	expect(unreadLeft({ view: "source", id: 2, itemId: 1 }, status)).toBe(0);
	expect(unreadLeft({ view: "source", id: 5, itemId: 1 }, status)).toBe(0);
	// Starred and search have no unread count.
	expect(unreadLeft({ view: "starred", itemId: 1 }, status)).toBeNull();
	expect(unreadLeft({ view: "search", q: "x", itemId: 1 }, status)).toBeNull();
	// Nor is there one before the status loads.
	expect(unreadLeft({ view: "stream", itemId: 1 })).toBeNull();
});
