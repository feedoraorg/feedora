import type { Item } from "../../lib/apiTypes";

// Fewer words than this read as an excerpt rather than the article.
const SHORT_WORDS = 50;

/** Whether `url` is a web page, which links may lead to. */
export function isWebUrl(url: string): boolean {
	return /^https?:\/\//i.test(url);
}

export type Note = "pending" | "titleOnly" | "pdf" | "shortened";

/** What the reader says about the article's text, if anything. */
export function textNote(
	item: Pick<Item, "content_from" | "word_count">,
): Note | null {
	switch (item.content_from) {
		case null:
			return "pending";
		case "none":
			return "titleOnly";
		case "pdf":
			return "pdf";
		case "fallback":
			return "shortened";
		default:
			return item.word_count < SHORT_WORDS ? "shortened" : null;
	}
}

/** The discussion of the article, such as its Hacker News thread, with the
    source it was found on. */
export function discussion(
	item: Pick<Item, "sources">,
): { url: string; source: string } | null {
	for (const source of item.sources) {
		if (source.comments_url && isWebUrl(source.comments_url)) {
			return { url: source.comments_url, source: source.title };
		}
	}
	return null;
}
