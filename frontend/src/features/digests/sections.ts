// SPDX-License-Identifier: AGPL-3.0-only

import type { DigestTheme } from "../../lib/apiTypes";

/** A digest's text cut for the page (product §8): the opening, then each
    story's section with its link to its article taken out, for the app to
    write that link itself; the stories given as headlines only, listed
    apart. A part without exactly one link to one of the digest's articles
    stays as the model wrote it. */
export type DigestPart =
	| { kind: "text"; markdown: string }
	| { kind: "story"; markdown: string; id: number };

export type DigestHeadline = { title: string; id: number };

const LINK = /\[[^\]\n]*\]\(feedora:item\/([1-9]\d{0,18})\)/g;
const LIST_ITEM = /^\s*(?:[-*+]|\d{1,3}[.)])\s+(.*)$/;
// What can be left around a removed link: separators and empty brackets.
const LEFTOVER = /(?:\s*(?:[-–—:·|•→]|\(\s*\)|\[\s*\]))+\s*$/;

export function digestParts(
	markdown: string,
	articles: ReadonlySet<number>,
): { parts: DigestPart[]; headlines: DigestHeadline[] } {
	const parts: DigestPart[] = [];
	const headlines: DigestHeadline[] = [];
	for (const section of cleaned(markdown).split(/\n(?=## )/)) {
		const kept: string[] = [];
		let isListed = false;
		for (const line of section.split("\n")) {
			const item = line.match(LIST_ITEM)?.[1];
			const ids = item === undefined ? [] : linked(item, articles);
			const [id] = ids;
			if (item !== undefined && id !== undefined && ids.length === 1) {
				headlines.push({ title: plain(unlink(item)), id });
				isListed = true;
			} else kept.push(line);
		}
		const rest = kept.join("\n").trim();
		const lines = rest.split("\n");
		// A heading the model gave its headlines alone: the app's own replaces it.
		if (isListed && lines.every((line) => !line.trim() || /^#/.test(line)))
			continue;
		if (!rest) continue;
		const ids = linked(rest, articles);
		const [id] = ids;
		if (id !== undefined && ids.length === 1)
			parts.push({ kind: "story", markdown: unlink(rest), id });
		else parts.push({ kind: "text", markdown: rest });
	}
	return { parts, headlines };
}

const FENCE = /^\s{0,3}(```|~~~)/;
const HEADING = /^\s{0,3}#{1,6}\s+(.*?)(?:\s+#+)?\s*$/;
// A separator line, or a setext underline that makes the line above a heading.
const RULE = /^\s{0,3}(?:(?:[-*_]\s*){3,}|=+)\s*$/;
const BOLD_LINE = /^\s*(\*\*|__)((?:(?!\1).)+)\1\s*$/;
// The longest bold-only line taken as a heading; a sentence's end makes it a
// paragraph.
const HEADING_LENGTH = 150;
const SENTENCE_END = /[.!?…。！？]$/;

/** The model's Markdown in one shape whatever its habits (architecture §12):
    any heading level, and a short bold-only line, as a section's heading;
    no separator lines (nor the setext underlines that turn the paragraph
    above them into a heading); no paragraph wholly in bold. Code blocks stay
    as they are. */
export function cleaned(markdown: string): string {
	const lines: string[] = [];
	let inCode = false;
	for (const line of markdown.split("\n")) {
		if (FENCE.test(line)) inCode = !inCode;
		if (inCode || FENCE.test(line)) {
			lines.push(line);
			continue;
		}
		if (RULE.test(line)) continue;
		const heading = line.match(HEADING)?.[1];
		if (heading !== undefined) {
			lines.push(`## ${plain(heading)}`);
			continue;
		}
		const bold = line.match(BOLD_LINE)?.[2]?.trim();
		if (bold === undefined) lines.push(line);
		else if (bold.length <= HEADING_LENGTH && !SENTENCE_END.test(bold))
			lines.push(`## ${bold.replace(/:$/, "")}`);
		else lines.push(bold);
	}
	return lines.join("\n");
}

/** A digest's text while it streams: cleaned as the page cleans it, without
    its links to articles, which the app replaces with its footers once it's
    written, nor the link still being written at its end. */
export function streamed(markdown: string): string {
	return cleaned(markdown)
		.replace(PARTIAL_LINK, "")
		.split("\n")
		.flatMap((line) => {
			if (!line.includes("feedora:item/")) return [line];
			const kept = unlink(line);
			// A line that held only the link goes with it.
			return kept ? [kept] : [];
		})
		.join("\n")
		.trim();
}

const PARTIAL_LINK = /\[[^\]\n]*(?:\]\([^)\n]*)?$/;

/** The ids of the digest's articles that `text` links to. */
function linked(text: string, articles: ReadonlySet<number>): number[] {
	return [...text.matchAll(LINK)]
		.map((match) => Number(match[1]))
		.filter((id) => articles.has(id));
}

/** `text` without its links to articles, nor what only led to them. */
function unlink(text: string): string {
	return text
		.split("\n")
		.map((line) =>
			line.includes("feedora:item/")
				? line.replace(LINK, "").replace(LEFTOVER, "").trimEnd()
				: line,
		)
		.join("\n")
		.trim();
}

/** A headline as plain text: without its emphasis marks, its escaped
    characters (the app's own headline lines escape a title's) as written. */
function plain(text: string): string {
	return text
		.replace(/(?<!\\)(\*\*|__|\*|`)/g, "")
		.replace(/\\([\\`*_[\]()<>#|~!])/g, "$1")
		.trim();
}

/** Whether a headline line holds the model's brief sentence rather than the
    article's title, which the app's own lines give. */
export function isBrief(text: string, title: string): boolean {
	// As the line's text is read: without emphasis marks, spaces as one.
	const words = (value: string) =>
		value.replace(/[*_`]/g, "").split(/\s+/).join(" ").trim();
	return !!text && words(text) !== words(title);
}

/** One theme's stories and headlines, or Other stories' (`theme` null). */
export type DigestGroup = {
	theme: DigestTheme | null;
	parts: DigestPart[];
	headlines: DigestHeadline[];
};

/** A digest's parts by theme (product §8, Themes): the text before its first
    story, then each theme's stories and headlines, then Other stories, the
    rest; without themes, one group of the stories and headlines. */
export function grouped(
	parts: readonly DigestPart[],
	headlines: readonly DigestHeadline[],
	themes: readonly DigestTheme[],
): { intro: DigestPart[]; groups: DigestGroup[] } {
	const first = parts.findIndex((part) => part.kind === "story");
	const intro = first === -1 ? [...parts] : parts.slice(0, first);
	const rest = first === -1 ? [] : parts.slice(first);
	if (themes.length === 0)
		return {
			intro,
			groups:
				rest.length || headlines.length
					? [{ theme: null, parts: rest, headlines: [...headlines] }]
					: [],
		};
	const themeOf = new Map(
		themes.flatMap((theme) => theme.items.map((id) => [id, theme] as const)),
	);
	const groups: DigestGroup[] = themes.map((theme) => ({
		theme,
		parts: [],
		headlines: [],
	}));
	const other: DigestGroup = { theme: null, parts: [], headlines: [] };
	const groupOf = (id: number | null) => {
		const theme = id === null ? undefined : themeOf.get(id);
		return theme ? (groups[themes.indexOf(theme)] ?? other) : other;
	};
	// A part left as written follows the story before it.
	let last: DigestGroup = groups[0] ?? other;
	for (const part of rest) {
		if (part.kind === "story") last = groupOf(part.id);
		last.parts.push(part);
	}
	for (const headline of headlines)
		groupOf(headline.id).headlines.push(headline);
	const shown = groups.filter((g) => g.parts.length || g.headlines.length);
	if (other.parts.length || other.headlines.length) shown.push(other);
	return { intro, groups: shown };
}
