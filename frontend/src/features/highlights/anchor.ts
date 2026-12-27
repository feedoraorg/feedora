// SPDX-License-Identifier: AGPL-3.0-only

// Text quote anchoring (architecture §14, Highlights): a highlight is its exact
// text, up to 32 characters around it and its offset in the article's text,
// that text being the body's text nodes in order with runs of white space
// counted as one space. Offsets are UTF-16 code units, as the DOM counts them.
// Pure functions over the nodes' strings; dom.ts maps them to the page.

export const MAX_QUOTE = 5_000;
export const CONTEXT = 32;

/** The text anchored to and where each of its characters comes from. */
export type TextIndex = {
	text: string;
	/** For each character of `text`, the part it is in… */
	part: Int32Array;
	/** …and its offset in that part. */
	offset: Int32Array;
};

/** What a highlight stores to be found again. */
export type Anchor = {
	quote: string;
	prefix: string;
	suffix: string;
	start: number;
};

const SPACE = /\s/;

/** The text of `parts` (the text nodes' contents, in order), with each run of
    white space, across parts too, kept as its first character turned into a
    space. */
export function indexText(parts: readonly string[]): TextIndex {
	let size = 0;
	for (const part of parts) size += part.length;
	const chars: string[] = [];
	const part = new Int32Array(size);
	const offset = new Int32Array(size);
	let length = 0;
	let inSpace = false;
	parts.forEach((value, p) => {
		for (let o = 0; o < value.length; o++) {
			const char = value[o] ?? "";
			const isSpace = SPACE.test(char);
			if (isSpace && inSpace) continue;
			inSpace = isSpace;
			chars.push(isSpace ? " " : char);
			part[length] = p;
			offset[length] = o;
			length++;
		}
	});
	return {
		text: chars.join(""),
		part: part.subarray(0, length),
		offset: offset.subarray(0, length),
	};
}

/** The offset in the text of the boundary at `offset` in part `part`: the
    first character at or after it, the text's length past the end. */
export function positionOf(
	index: TextIndex,
	part: number,
	offset: number,
): number {
	let low = 0;
	let high = index.text.length;
	while (low < high) {
		const middle = (low + high) >>> 1;
		const p = index.part[middle] ?? 0;
		const o = index.offset[middle] ?? 0;
		if (p < part || (p === part && o < offset)) low = middle + 1;
		else high = middle;
	}
	return low;
}

/** The anchor of the text from `start` to `end`, white space at its ends left
    out; null when nothing but space is left or it is too long. */
export function anchorOf(
	index: TextIndex,
	start: number,
	end: number,
): Anchor | null {
	const { text } = index;
	let from = Math.max(0, start);
	let to = Math.min(text.length, end);
	while (from < to && text[from] === " ") from++;
	while (to > from && text[to - 1] === " ") to--;
	if (from >= to || to - from > MAX_QUOTE) return null;
	let before = Math.max(0, from - CONTEXT);
	if (splits(text, before)) before++;
	let after = Math.min(text.length, to + CONTEXT);
	if (splits(text, after)) after--;
	return {
		quote: text.slice(from, to),
		prefix: text.slice(before, from),
		suffix: text.slice(to, after),
		start: from,
	};
}

/** Whether `at` falls inside a surrogate pair, where a slice would hold
    half a character. */
function splits(text: string, at: number): boolean {
	const code = text.charCodeAt(at);
	return at > 0 && code >= 0xdc00 && code <= 0xdfff;
}

// A quote said thousands of times in one article is no anchor.
const MAX_OCCURRENCES = 1_000;

/** Where the anchor's quote is in the text now: at its offset; else the
    occurrence whose surroundings match the most of its prefix and suffix,
    then the nearest to its offset; null when the quote is gone. */
export function findAnchor(
	index: TextIndex,
	anchor: Anchor,
): [number, number] | null {
	const { text } = index;
	const { quote, start } = anchor;
	if (!quote) return null;
	if (text.startsWith(quote, start)) return [start, start + quote.length];
	let best: { at: number; score: number; distance: number } | null = null;
	let at = text.indexOf(quote);
	for (let n = 0; at !== -1 && n < MAX_OCCURRENCES; n++) {
		const score =
			sameBefore(text, at, anchor.prefix) +
			sameAfter(text, at + quote.length, anchor.suffix);
		const distance = Math.abs(at - start);
		if (
			!best ||
			score > best.score ||
			(score === best.score && distance < best.distance)
		)
			best = { at, score, distance };
		at = text.indexOf(quote, at + 1);
	}
	return best ? [best.at, best.at + quote.length] : null;
}

/** How many characters of `prefix`, from its end, the text has before `at`. */
function sameBefore(text: string, at: number, prefix: string): number {
	let n = 0;
	while (
		n < prefix.length &&
		at - n - 1 >= 0 &&
		text[at - n - 1] === prefix[prefix.length - n - 1]
	)
		n++;
	return n;
}

/** How many characters of `suffix`, from its start, the text has at `at`. */
function sameAfter(text: string, at: number, suffix: string): number {
	let n = 0;
	while (n < suffix.length && text[at + n] === suffix[n]) n++;
	return n;
}
