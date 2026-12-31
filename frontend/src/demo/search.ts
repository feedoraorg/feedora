// SPDX-License-Identifier: AGPL-3.0-only

// The demo's search (architecture §4, Demo), as the server's full-text one
// (items/query.py and items/search.py), over the recorded articles: words,
// "phrases", -excluded ones, the filters, the two orders and the snippets.
// Search by meaning isn't there: it needs the server's model.
import type { Item, ItemRow, SearchPage } from "../lib/apiTypes";
import { type Lists, PAGE_SIZE } from "./lists";
import type { Marks } from "./marks";

// As the server's: a title's match weighs 5 times a text's, and a snippet has
// about 200 characters, 50 of them before its first match.
const TITLE_WEIGHT = 5;
const SNIPPET = 200;
const LEAD = 50;
// The weighing of FTS5's bm25().
const K1 = 1.2;
const B = 0.75;

const WORD = /[\p{L}\p{N}]+/gu;

function foldCharacter(character: string): string {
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
	const end = prefix ? "" : "(?![\\p{L}\\p{N}])";
	return `(?<![\\p{L}\\p{N}])${words.join("[^\\p{L}\\p{N}]+")}${end}`;
}

/** What `q` wants and excludes, as patterns; an exclusion begins with a minus,
    and the last plain word is a prefix while it's typed. */
function parse(q: string): { wanted: string[]; excluded: string[] } {
	const parts = [...q.normalize("NFC").matchAll(/(-?)(?:"([^"]*)"?|(\S+))/g)]
		.map(([, minus, phrase, word]) => ({
			minus: minus === "-",
			plain: !phrase,
			words: fold(word ?? phrase ?? "").match(WORD) ?? [],
		}))
		.filter(({ words }) => words.length > 0);
	const wanted: string[] = [];
	const excluded: string[] = [];
	for (const [n, { minus, plain, words }] of parts.entries()) {
		const prefix = plain && !minus && n === parts.length - 1 && !/\s$/.test(q);
		(minus ? excluded : wanted).push(pattern(words, prefix));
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

type Prepared = {
	text: string;
	foldedText: string;
	foldedTitle: string;
	/** Its words, which bm25() counts. */
	length: number;
};
const prepared = new WeakMap<ItemRow, Prepared>();

function prepare(row: ItemRow, item: Item | undefined): Prepared {
	const known = prepared.get(row);
	if (known) return known;
	const text = readable(item?.text ?? "");
	const foldedText = fold(text);
	const foldedTitle = fold(row.title.normalize("NFC"));
	const length = `${foldedTitle} ${foldedText}`.match(WORD)?.length ?? 0;
	const made = { text, foldedText, foldedTitle, length };
	prepared.set(row, made);
	return made;
}

const count = (text: string, term: string) =>
	text.match(new RegExp(term, "gu"))?.length ?? 0;

/** A page of the articles matching `q`, as GET /api/search answers. */
export function search(
	data: Lists,
	marks: Marks,
	query: URLSearchParams,
	itemOf: (id: number) => Item | undefined,
): SearchPage {
	const { wanted, excluded } = parse(query.get("q") ?? "");
	if (!wanted.length) return { items: [], next_cursor: null };
	const all = Object.values(data.rows).map((row) => ({
		row: marks.apply(row),
		...prepare(row, itemOf(row.id)),
	}));
	const average = all.reduce((sum, { length }) => sum + length, 0) / all.length;
	// How often each term is found, a title's counting for more.
	const found = all.map((article) => ({
		...article,
		hits: wanted.map(
			(term) =>
				TITLE_WEIGHT * count(article.foldedTitle, term) +
				count(article.foldedText, term),
		),
	}));
	const rarity = wanted.map((_, n) => {
		const having = found.filter(({ hits }) => hits[n]).length;
		return Math.max(
			Math.log((all.length - having + 0.5) / (having + 0.5)),
			1e-6,
		);
	});
	const score = ({ hits, length }: (typeof found)[number]) =>
		hits.reduce(
			(sum, hit, n) =>
				sum +
				((rarity[n] ?? 0) * hit * (K1 + 1)) /
					(hit + K1 * (1 - B + (B * length) / average)),
			0,
		);
	const passes = passing(query, itemOf);
	const newestFirst = (a: ItemRow, b: ItemRow) =>
		a.listed_at === b.listed_at
			? b.id - a.id
			: a.listed_at < b.listed_at
				? 1
				: -1;
	const matches = found
		.filter(
			({ row, hits, foldedTitle, foldedText }) =>
				hits.every((hit) => hit > 0) &&
				!excluded.some(
					(term) => count(foldedTitle, term) || count(foldedText, term),
				) &&
				passes(row),
		)
		.sort((a, b) =>
			query.get("order") === "latest"
				? newestFirst(a.row, b.row)
				: score(b) - score(a) || a.row.id - b.row.id,
		);
	const start = Number(query.get("cursor") ?? 0) || 0;
	const end = start + PAGE_SIZE;
	return {
		items: matches.slice(start, end).map(({ row, text, foldedText }) => ({
			...row,
			snippet: snippet(text, foldedText, wanted),
		})),
		next_cursor: end < matches.length ? String(end) : null,
	};
}

/** Whether a row passes the search's filters. */
function passing(
	query: URLSearchParams,
	itemOf: (id: number) => Item | undefined,
): (row: ItemRow) => boolean {
	const source = Number(query.get("source"));
	const topic = Number(query.get("topic"));
	const time = (name: string) => Date.parse(query.get(name) ?? "");
	const [since, until] = [time("since"), time("until")];
	return (row) =>
		(!source || row.sources.some(({ id }) => id === source)) &&
		(!topic || !!itemOf(row.id)?.topics.some(({ id }) => id === topic)) &&
		(query.get("starred") !== "true" || row.starred) &&
		!(Date.parse(row.listed_at) < since) &&
		!(Date.parse(row.listed_at) >= until);
}

/** The part of the text where the most different terms match, the earliest
    one, cut at spaces, with its matches marked; its beginning when only the
    title matches. */
function snippet(
	text: string,
	folded: string,
	terms: string[],
): SearchPage["items"][number]["snippet"] {
	const matches = terms
		.flatMap((term, n) =>
			[...folded.matchAll(new RegExp(term, "gu"))].map((match) => ({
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
	const segments: { text: string; match: boolean }[] = [];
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
