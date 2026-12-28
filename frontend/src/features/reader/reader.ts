// SPDX-License-Identifier: AGPL-3.0-only

import { isMarkView } from "../../app/boot";
import type { ListRoute } from "../../app/router";
import type { Item, Status } from "../../lib/apiTypes";
import { SCROLL_SLOP } from "../../lib/scroll";
import { listViewOf, markAllCount } from "../list/items";

type Markdown = typeof import("./renderer");

// A text read in less time than this, about 50 French words, is an excerpt
// rather than the article.
const SHORT_SECONDS = 15;

let loaded: Markdown | undefined;
let loading: Promise<Markdown> | undefined;

/** The Markdown renderer, once loaded. */
export function markdownModule(): Markdown | undefined {
	return loaded;
}

/** Loads the Markdown renderer, once: it isn't part of the initial bundle. */
export function loadMarkdown(): Promise<Markdown> {
	loading ??= import("./renderer").then(
		(module) => {
			loaded = module;
			return module;
		},
		(error: unknown) => {
			// Tried again the next time an article opens.
			loading = undefined;
			throw error;
		},
	);
	return loading;
}

/** Whether `url` is a web page, which links may lead to. */
export function isWebUrl(url: string): boolean {
	return /^https?:\/\//i.test(url);
}

/** The site of a web page's address, as labels name it. */
export function siteOf(url: string): string {
	return new URL(url).hostname.replace(/^www\./, "");
}

/** The date the reader shows: a Hacker News story's is when it was posted,
    as the front page lists it at its arrival. */
export function dateOf(item: Pick<Item, "listed_at" | "hacker_news">): string {
	return item.hacker_news?.posted_at ?? item.listed_at;
}

export type Note =
	| "pending"
	| "titleOnly"
	| "pdf"
	| "shortened"
	| "removed"
	| "paywall"
	| "challenge"
	| "region";

/** What the reader says about the article's text, if anything: why the page
    gave only a part of it, when the page said, in place of "Shortened". */
export function textNote(
	item: Pick<
		Item,
		| "content_from"
		| "expected_seconds"
		| "text_removed"
		| "page_blocked"
		| "own_text"
		| "hacker_news"
	>,
): Note | null {
	const note = textKind(item);
	// The card of the page it links to says it.
	if (note === "titleOnly" && item.hacker_news?.link) return null;
	// Use feed text keeps the page's reason, which no longer explains the text.
	return note === "shortened" &&
		item.page_blocked &&
		item.content_from !== "feed"
		? item.page_blocked
		: note;
}

function textKind(
	item: Pick<
		Item,
		"content_from" | "expected_seconds" | "text_removed" | "own_text"
	>,
): Note | null {
	// Keep article text removed it; Re-fetch article brings it back.
	if (item.text_removed) return "removed";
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
			// An email, a post or a video's description is whole however short.
			return item.expected_seconds < SHORT_SECONDS && !item.own_text
				? "shortened"
				: null;
	}
}

/** The discussions of the article, such as its Hacker News and Reddit
    threads, one per name they are shown by: their discussion site's, else
    that of the source they were found on; in the order of its sources. */
export function discussions(
	item: Pick<Item, "sources">,
): { url: string; site: string }[] {
	const found: { url: string; site: string }[] = [];
	for (const source of item.sources) {
		if (!source.comments_url || !isWebUrl(source.comments_url)) continue;
		const site = source.comments_site ?? source.title;
		if (!found.some((thread) => thread.site === site)) {
			found.push({ url: source.comments_url, site });
		}
	}
	return found;
}

/** The articles before and after article `id` in the loaded list, null at
    either end or when the article isn't in it. */
export function neighbors<T extends { id: number }>(
	articles: readonly T[],
	id: number,
): { previous: T | null; next: T | null } {
	const index = articles.findIndex((article) => article.id === id);
	if (index < 0) return { previous: null, next: null };
	return {
		previous: articles[index - 1] ?? null,
		next: articles[index + 1] ?? null,
	};
}

/** Whether the phone's bottom bar hides after the reader scrolled by `delta`
    pixels (positive: down): it hides while reading on and comes back on
    scrolling up, and at the end of the article. */
export function barHidden(
	hidden: boolean,
	delta: number,
	atEnd: boolean,
): boolean {
	if (atEnd) return false;
	if (delta > SCROLL_SLOP) return true;
	if (delta < -SCROLL_SLOP) return false;
	return hidden;
}

/** The unread articles left to read in the view the article opened from,
    as Mark all as read counts them: the open one is read already, and
    arrivals not in the list yet wait for Refresh. Null in views without an
    unread count (Starred, search) and until the status loads. */
export function unreadLeft(route: ListRoute, status?: Status): number | null {
	const view = listViewOf(route);
	if (!view || isMarkView(view) || !status) return null;
	return markAllCount(view, status);
}
