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
	for (const section of markdown.split(/\n(?=## )/)) {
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
