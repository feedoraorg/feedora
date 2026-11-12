import type {
	ArticleSummary,
	DiscussionSummary,
	Item,
} from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { articleTime, isoDate } from "../../lib/time";
import { discussionBlocks } from "../summary/summary";
import { copyText } from "./clipboard";

type Article = Pick<
	Item,
	"title" | "url" | "author" | "published_at" | "first_seen_at" | "sources"
> & {
	text: string | null;
	summary?: Pick<ArticleSummary, "tldr" | "points"> | null;
	discussion_summary?: Pick<DiscussionSummary, "text"> | null;
};

// The extraction keeps an image's declared size on its URL (markdown.ts),
// which means nothing outside Feedora.
const SIZE_MARKER = /#feedora-size=\d{1,5}x\d{1,5}(?=[)\s])/g;

/** The article as Markdown for a notes app: its title as a heading, a line
    with the source linked to the original, the date and the author, its
    summary under "Summary" and its discussion's under "Discussion" when it
    has them, then the readable text. */
export function articleMarkdown(item: Article, timeZone: string): string {
	const source = item.sources[0]?.title.trim() || hostOf(item.url);
	const line = [
		source ? `[${escapeLinkText(source)}](${linkTarget(item.url)})` : null,
		isoDate(articleTime(item), timeZone),
		item.author?.trim() || null,
	].filter((part) => part !== null);
	const blocks = [`# ${oneLine(item.title)}`, line.join(" · ")];
	if (item.summary) {
		const { tldr, points } = item.summary;
		const tldrLines = tldr.trim().split("\n").map(plainLine);
		blocks.push(`## ${t("summary.title")}`, tldrLines.join("\n"));
		if (points.length) {
			blocks.push(points.map((point) => `- ${plainLine(point)}`).join("\n"));
		}
	}
	if (item.discussion_summary) {
		blocks.push(`## ${t("summary.discussion")}`);
		for (const block of discussionBlocks(item.discussion_summary.text)) {
			blocks.push(
				"line" in block
					? plainLine(block.line)
					: block.points.map((point) => `- ${plainLine(point)}`).join("\n"),
			);
		}
	}
	const text = item.text?.replace(SIZE_MARKER, "").trim();
	if (text) blocks.push(text);
	return `${blocks.join("\n\n")}\n`;
}

/** Copies the article as Markdown, with a toast either way. */
export async function copyMarkdown(item: Article, timeZone: string) {
	await copyText(articleMarkdown(item, timeZone), t("reader.markdownCopied"));
}

/** A line of the model's text as plain text: what would start a heading,
    a quote, a list, a rule or code is escaped. */
function plainLine(line: string): string {
	return line
		.trimStart()
		.replace(/^(#|>|[-+*](?=\s|$)|[-=_*]{3,}\s*$|`{3}|~{3})/, "\\$1")
		.replace(/^(\d+)([.)])(?=\s|$)/, "$1\\$2");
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
