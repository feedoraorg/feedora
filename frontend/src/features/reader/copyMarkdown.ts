// SPDX-License-Identifier: AGPL-3.0-only

import type {
	ArticleSummary,
	DiscussionSummary,
	Highlight,
	Item,
} from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { isoDate } from "../../lib/time";
import { separatedBlocks, summaryMarkdown } from "../summary/summary";
import { copyText } from "./clipboard";
import { dateOf } from "./reader";

type Article = Pick<
	Item,
	"title" | "url" | "author" | "listed_at" | "sources" | "hacker_news"
> & {
	text: string | null;
	summary?: Pick<ArticleSummary, "tldr" | "points"> | null;
	discussion_summary?: Pick<DiscussionSummary, "text"> | null;
	highlights?: Pick<Highlight, "quote" | "note" | "start">[];
};

// The extraction keeps an image's declared size on its URL (markdown.ts),
// which means nothing outside Feedora.
const SIZE_MARKER = /#feedora-size=\d{1,5}x\d{1,5}(?=[)\s])/g;
// …and a video file's size and poster (#feedora-media&…).
const MEDIA_MARKER = /#feedora-media(?:&[^)\s]*)?(?=[)\s])/g;

/** The article as Markdown for a notes app: its title as a heading, a line
    with the source linked to the original, the date and the author, its
    summary under "Summary" and its discussion's under "Discussion" when it
    has them, then the readable text, and its highlights under "Highlights",
    each a quote with its note after it. */
export function articleMarkdown(item: Article, timeZone: string): string {
	const source = item.sources[0]?.title.trim() || hostOf(item.url);
	const line = [
		source ? `[${escapeLinkText(source)}](${linkTarget(item.url)})` : null,
		isoDate(dateOf(item), timeZone),
		item.author?.trim() || null,
	].filter((part) => part !== null);
	const blocks = [`# ${oneLine(item.title)}`, line.join(" · ")];
	// The summaries as the card renders them: Markdown, as the model wrote it.
	if (item.summary) {
		blocks.push(
			`## ${t("summary.article")}`,
			separatedBlocks(summaryMarkdown(item.summary)).trim(),
		);
	}
	if (item.discussion_summary) {
		blocks.push(
			`## ${t("summary.discussion")}`,
			separatedBlocks(item.discussion_summary.text).trim(),
		);
	}
	const text = item.text
		?.replace(SIZE_MARKER, "")
		.replace(MEDIA_MARKER, "")
		.trim();
	if (text) blocks.push(text);
	if (item.highlights?.length) {
		blocks.push(`## ${t("highlights.title")}`);
		for (const { quote, note } of [...item.highlights].sort(
			(a, b) => a.start - b.start,
		)) {
			blocks.push(`> ${oneLine(quote)}`);
			if (note?.trim()) blocks.push(plainLines(note.trim()));
		}
	}
	return `${blocks.join("\n\n")}\n`;
}

/** Copies the article as Markdown, with a toast either way. */
export async function copyMarkdown(item: Article, timeZone: string) {
	await copyText(articleMarkdown(item, timeZone), t("reader.markdownCopied"));
}

/** A note as written: its lines kept, none read as a quote, heading or
    list item. */
function plainLines(text: string): string {
	return text
		.split("\n")
		.map((line) =>
			line
				.trimEnd()
				.replace(/^(\s*)([>#+*-])/, "$1\\$2")
				.replace(/^(\s*\d+)([.)])/, "$1\\$2"),
		)
		.join("  \n");
}

function oneLine(text: string): string {
	return text.replace(/\s+/g, " ").trim();
}

function escapeLinkText(text: string): string {
	return oneLine(text).replace(/[\\[\]]/g, "\\$&");
}

const ESCAPES: Record<string, string> = { " ": "%20", "(": "%28", ")": "%29" };

/** The URL as a link target: spaces and parentheses would end it early. */
function linkTarget(url: string): string {
	return url.replace(/[ ()]/g, (c) => ESCAPES[c] ?? c);
}

function hostOf(url: string): string | null {
	try {
		return new URL(url).host || null;
	} catch {
		return null;
	}
}
