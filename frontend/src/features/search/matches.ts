// SPDX-License-Identifier: AGPL-3.0-only

// The server's full-text search (items/query.py and items/search.py), over the
// articles this page holds: those kept for offline reading, or the demo's.
// matches.test.ts compares it with the server's. Search by meaning isn't
// there: it needs the server's model.
import type { ItemRow, SearchRow, Segment } from "../../lib/apiTypes";

// As the server's: a title's match weighs 5 times a text's, and a snippet has
// about 200 characters, 50 of them before its first match.
const TITLE_WEIGHT = 5;
const SNIPPET = 200;
const LEAD = 50;
// The weighing of FTS5's bm25().
const K1 = 1.2;
const B = 0.75;

// The scripts written without spaces: each of their characters is a word.
const UNSPACED = String.raw`\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Thai}\p{Script=Lao}\p{Script=Myanmar}\p{Script=Khmer}`;
const LETTER = String.raw`\p{L}\p{N}\p{M}`;
const SPACED_LETTER = `(?![${UNSPACED}])[${LETTER}]`;
const WORD = new RegExp(`[${UNSPACED}]|(?:${SPACED_LETTER})+`, "gu");
const IS_UNSPACED = new RegExp(`^[${UNSPACED}]$`, "u");
// What a text may have inside a word and a query not (items/search_index.py):
// the vowels of Hebrew and Arabic, the dots below and the joiners of India's.
const LEFT_OUT = String.raw`\u0591-\u05bd\u05bf\u05c1\u05c2\u05c4\u05c5\u05c7\u0610-\u061a\u0640\u064b-\u065f\u0670\u06d6-\u06dc\u06df-\u06e4\u06e7\u06e8\u06ea-\u06ed\u093c\u09bc\u0a3c\u0abc\u0b3c\u0cbc\u200c\u200d`;
const LEFT_OUT_MARK = new RegExp(`[${LEFT_OUT}]`, "gu");
const MARKED = /[\u0590-\u0dff]/g;

function foldCharacter(character: string): string {
	// が is another letter than か, not one with an accent.
	if (IS_UNSPACED.test(character)) return character;
	const base = character.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase();
	if (base.length === character.length) return base;
	const lower = character.toLowerCase();
	return lower.length === character.length ? lower : character;
}

/** Lowercase, without accents, character for character: a place in the folded
    text is the same place in the text. */
export function fold(text: string): string {
	return text
		.replace(/[A-Z]+/g, (found) => found.toLowerCase())
		.replace(
			// biome-ignore lint/suspicious/noControlCharactersInRegex: what isn't ASCII
			/[^\x00-\x7f]/gu,
			foldCharacter,
		);
}

/** A term of a query as a pattern: its words one after the other, whole,
    apart from the last one of a `prefix`. */
function pattern(words: string[], prefix: boolean): string {
	const isSpaced = (word = "") => !IS_UNSPACED.test(word);
	const last = words.at(-1);
	let made = isSpaced(words[0]) ? `(?<!${SPACED_LETTER})` : "";
	for (const [n, word] of words.entries()) {
		if (n > 0)
			made += `[^${LETTER}]${isSpaced(words[n - 1]) && isSpaced(word) ? "+" : "*"}`;
		made += word.replace(MARKED, `$&[${LEFT_OUT}]*`);
	}
	return isSpaced(last) && !prefix ? `${made}(?!${SPACED_LETTER})` : made;
}

/** What `q` wants and excludes, as patterns; an exclusion begins with a minus,
    and the last plain word is a prefix while it's typed. */
function parse(q: string): { wanted: RegExp[]; excluded: RegExp[] } {
	const parts = [...q.normalize("NFC").matchAll(/(-?)(?:"([^"]*)"?|(\S+))/g)]
		.map(([, minus, phrase, word]) => ({
			minus: minus === "-",
			plain: !phrase,
			words:
				fold((word ?? phrase ?? "").replace(LEFT_OUT_MARK, "")).match(WORD) ??
				[],
		}))
		.filter(({ words }) => words.length > 0);
	const wanted: RegExp[] = [];
	const excluded: RegExp[] = [];
	for (const [n, { minus, plain, words }] of parts.entries()) {
		const prefix = plain && !minus && n === parts.length - 1 && !/\s$/.test(q);
		(minus ? excluded : wanted).push(new RegExp(pattern(words, prefix), "gu"));
	}
	return { wanted, excluded };
}

/** The Markdown's text without its marks and link targets, on one line. */
export function readable(markdown: string): string {
	return markdown
		.normalize("NFC")
		.replace(/(?<!\\)\]\((?:<(?:(?!\]\()[^>])*>|(?:(?!\]\()[^)\s])*)\)/g, "] ")
		.replace(/\\([^\p{L}\p{N}_\s])/gu, "$1")
		.replace(/^[ \t]*(?:#{1,6}|>|[-*+]|\d+[.)])[ \t]+|^[ \t:|-]+$/gm, " ")
		.replace(/\*+|_{2,}|~~|`+|!?\[|\]|\|/g, " ")
		.replace(/\s+/g, " ")
		.trim();
}

/** What is searched of an article: to keep, as it takes the longest. */
export type Searchable = {
	text: string;
	foldedText: string;
	foldedTitle: string;
	/** Its words, which bm25() counts. */
	length: number;
};

export function searchable(title: string, markdown: string | null): Searchable {
	const text = readable(markdown ?? "");
	const foldedText = fold(text);
	const foldedTitle = fold(title.normalize("NFC"));
	const length = `${foldedTitle} ${foldedText}`.match(WORD)?.length ?? 0;
	return { text, foldedText, foldedTitle, length };
}

export type Article<Row extends ItemRow> = {
	row: Row;
	topics: readonly number[];
	words: Searchable;
};

const count = (text: string, term: RegExp) => text.match(term)?.length ?? 0;

/** The articles matching GET /api/search's `query`, in its order: each row
    with its snippet, made on use. */
export function matchesOf<Row extends ItemRow>(
	articles: readonly Article<Row>[],
	query: URLSearchParams,
): { row: Row; snippet: () => SearchRow["snippet"] }[] {
	const { wanted, excluded } = parse(query.get("q") ?? "");
	if (!wanted.length) return [];
	// How often each term is found, a title's counting for more.
	const found = articles.map((article) => ({
		...article,
		hits: wanted.map(
			(term) =>
				TITLE_WEIGHT * count(article.words.foldedTitle, term) +
				count(article.words.foldedText, term),
		),
	}));
	const score = scoring(found);
	const passes = passing(query);
	const isLatest = query.get("order") === "latest";
	return found
		.filter(
			({ hits, words, ...article }) =>
				hits.every((hit) => hit > 0) &&
				!excluded.some(
					(term) =>
						count(words.foldedTitle, term) || count(words.foldedText, term),
				) &&
				passes(article),
		)
		.map((article) => ({ ...article, score: score(article) }))
		.sort((a, b) =>
			isLatest
				? newestFirst(a.row, b.row)
				: b.score - a.score || a.row.id - b.row.id,
		)
		.map(({ row, words }) => ({ row, snippet: () => snippet(words, wanted) }));
}

const newestFirst = (a: ItemRow, b: ItemRow) =>
	a.listed_at === b.listed_at
		? b.id - a.id
		: a.listed_at < b.listed_at
			? 1
			: -1;

type Found = { hits: number[]; words: Searchable };

/** How well an article of `all` matches, as bm25() weighs it. */
function scoring(all: readonly Found[]): (found: Found) => number {
	const average =
		all.reduce((sum, { words }) => sum + words.length, 0) / all.length;
	const rarity = all[0]?.hits.map((_, n) => {
		const having = all.filter(({ hits }) => hits[n]).length;
		return Math.max(
			Math.log((all.length - having + 0.5) / (having + 0.5)),
			1e-6,
		);
	});
	return ({ hits, words }) =>
		hits.reduce(
			(sum, hit, n) =>
				sum +
				((rarity?.[n] ?? 0) * hit * (K1 + 1)) /
					(hit + K1 * (1 - B + (B * words.length) / average)),
			0,
		);
}

/** Whether an article passes the search's filters. */
function passing(query: URLSearchParams) {
	const source = Number(query.get("source"));
	const topic = Number(query.get("topic"));
	const time = (name: string) => Date.parse(query.get(name) ?? "");
	const [since, until] = [time("since"), time("until")];
	return ({ row, topics }: Pick<Article<ItemRow>, "row" | "topics">) =>
		(!source || row.sources.some(({ id }) => id === source)) &&
		(!topic || topics.includes(topic)) &&
		(query.get("starred") !== "true" || row.starred) &&
		!(Date.parse(row.listed_at) < since) &&
		!(Date.parse(row.listed_at) >= until);
}

/** The part of the text where the most different terms match, the earliest
    one, cut at spaces, with its matches marked; its beginning when only the
    title matches. */
function snippet(
	{ text, foldedText }: Searchable,
	terms: readonly RegExp[],
): Segment[] {
	const matches = terms
		.flatMap((term, n) =>
			[...foldedText.matchAll(term)].map((match) => ({
				begin: match.index,
				end: match.index + match[0].length,
				n,
			})),
		)
		.sort((a, b) => a.begin - b.begin || b.end - a.end);
	let first = 0;
	let most = 0;
	for (const [at, { begin }] of matches.entries()) {
		const near = matches
			.slice(at)
			.filter((match) => match.begin < begin + SNIPPET - LEAD);
		const terms = new Set(near.map(({ n }) => n)).size;
		if (terms > most) [first, most] = [at, terms];
	}
	const lead = matches[first]?.begin ?? 0;
	let start = Math.max(0, lead - LEAD);
	if (start) {
		const space = text.indexOf(" ", start);
		if (space >= 0 && space < lead) start = space + 1;
	}
	let end = start + SNIPPET;
	if (end < text.length) {
		const space = text.lastIndexOf(" ", end - 1);
		if (space > start) end = space;
	}
	const segments: Segment[] = [];
	const add = (part: string, match: boolean) => {
		if (part) segments.push({ text: part, match });
	};
	add(start > 0 ? "…" : "", false);
	let at = start;
	for (const match of matches.slice(first)) {
		if (match.begin >= end) break;
		// Inside the one before, such as a word of a phrase.
		if (match.begin < at) continue;
		// A match the cut falls inside is shown whole.
		end = Math.max(end, match.end);
		add(text.slice(at, match.begin), false);
		add(text.slice(match.begin, match.end), true);
		at = match.end;
	}
	add(text.slice(at, end), false);
	add(end < text.length ? "…" : "", false);
	return segments;
}
