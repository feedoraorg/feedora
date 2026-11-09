import type { Item } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { articleTime, isoDate } from "../../lib/time";
import { showToast } from "../../ui/toasts";

type Article = Pick<
	Item,
	"title" | "url" | "author" | "published_at" | "first_seen_at" | "sources"
> & { text: string | null };

// The extraction keeps an image's declared size on its URL (markdown.ts),
// which means nothing outside Feedora.
const SIZE_MARKER = /#feedora-size=\d{1,5}x\d{1,5}(?=[)\s])/g;

/** The article as Markdown for a notes app: its title as a heading, a line
    with the source linked to the original, the date and the author, then
    the readable text. */
export function articleMarkdown(item: Article, timeZone: string): string {
	const source = item.sources[0]?.title.trim() || hostOf(item.url);
	const line = [
		source ? `[${escapeLinkText(source)}](${linkTarget(item.url)})` : null,
		isoDate(articleTime(item), timeZone),
		item.author?.trim() || null,
	].filter((part) => part !== null);
	const blocks = [`# ${oneLine(item.title)}`, line.join(" · ")];
	const text = item.text?.replace(SIZE_MARKER, "").trim();
	if (text) blocks.push(text);
	return `${blocks.join("\n\n")}\n`;
}

/** Copies the article as Markdown, with a toast either way. */
export async function copyMarkdown(item: Article, timeZone: string) {
	try {
		// The clipboard needs https (or localhost).
		if (!navigator.clipboard) throw new Error("no clipboard");
		await navigator.clipboard.writeText(articleMarkdown(item, timeZone));
		showToast(t("reader.markdownCopied"));
	} catch {
		showToast(t("reader.copyFailed"));
	}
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
