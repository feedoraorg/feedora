import { expect, test } from "vitest";
import { discussion, isWebUrl, textNote } from "./reader";

test("notes texts that aren't the full article", () => {
	const note = (
		content_from: Parameters<typeof textNote>[0]["content_from"],
		word_count = 500,
	) => textNote({ content_from, word_count });
	expect(note(null)).toBe("pending");
	expect(note("none", 0)).toBe("titleOnly");
	expect(note("pdf", 0)).toBe("pdf");
	expect(note("fallback")).toBe("shortened");
	expect(note("page")).toBeNull();
	expect(note("feed")).toBeNull();
	expect(note("page", 49)).toBe("shortened");
	expect(note("feed", 50)).toBeNull();
});

test("the discussion is the first web page an appearance links to", () => {
	const source = (title: string, comments_url: string | null) => ({
		id: 1,
		title,
		comments_url,
	});
	expect(discussion({ sources: [source("Blog", null)] })).toBeNull();
	expect(
		discussion({
			sources: [
				source("Blog", null),
				source("Bad", "javascript:alert(1)"),
				source("Hacker News", "https://news.ycombinator.com/item?id=1"),
			],
		}),
	).toEqual({
		url: "https://news.ycombinator.com/item?id=1",
		source: "Hacker News",
	});
});

test("only http(s) URLs are web pages", () => {
	expect(isWebUrl("https://example.com/")).toBe(true);
	expect(isWebUrl("HTTP://example.com/")).toBe(true);
	expect(isWebUrl("javascript:alert(1)")).toBe(false);
	expect(isWebUrl("mailto:a@example.com")).toBe(false);
});
