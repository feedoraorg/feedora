// SPDX-License-Identifier: AGPL-3.0-only

/** What Listen reads (architecture §12): the rendered text's paragraphs,
    one utterance each, with a short spoken note in place of a code block,
    a table or a caption. Written against the few DOM members it uses, so
    that it's tested without a browser. */

/** The part of a DOM node this module reads. */
export type TextNode = {
	nodeType: number;
	nodeName: string;
	textContent: string | null;
	childNodes: ArrayLike<TextNode>;
	getAttribute?: (name: string) => string | null;
};

/** One paragraph: the element to highlight and what is said, in parts of a
    few sentences each, so that no utterance runs long (some voices stop
    after about 15 seconds). */
export type Paragraph<N extends TextNode = TextNode> = {
	element: N;
	parts: string[];
};

export type Notes = { code: string; table: string; caption: string };

const ELEMENT = 1;
const TEXT = 3;

/** Elements that start a paragraph of their own. */
const BLOCKS = new Set([
	"ADDRESS",
	"ARTICLE",
	"ASIDE",
	"BLOCKQUOTE",
	"DD",
	"DETAILS",
	"DIV",
	"DL",
	"DT",
	"FIGURE",
	"FOOTER",
	"H1",
	"H2",
	"H3",
	"H4",
	"H5",
	"H6",
	"HEADER",
	"HR",
	"LI",
	"OL",
	"P",
	"SECTION",
	"SUMMARY",
	"UL",
]);

/** Said in place of their text. */
const NOTED = { PRE: "code", TABLE: "table", FIGCAPTION: "caption" } as const;

/** Never read: no text a listener needs. */
const SILENT = new Set(["BUTTON", "IMG", "SCRIPT", "STYLE", "SVG", "VIDEO"]);

/** Longest part, in characters: about 14 seconds at a voice's usual pace.
    A paragraph is cut between sentences, and a longer sentence between
    words. */
const PART_LENGTH = 200;

/** The paragraphs of `root`, in reading order. */
export function paragraphs<N extends TextNode>(
	root: N,
	notes: Notes,
	lang?: string,
): Paragraph<N>[] {
	const found: Paragraph<N>[] = [];
	const add = (element: N, text: string) => {
		const clean = text.replace(/\s+/g, " ").trim();
		if (clean) found.push({ element, parts: split(clean, lang) });
	};
	const visit = (element: N) => {
		// Text and inline elements between blocks make a paragraph of the
		// element that holds them.
		let run = "";
		for (const child of Array.from(element.childNodes) as N[]) {
			if (child.nodeType === TEXT) {
				run += child.textContent ?? "";
				continue;
			}
			if (child.nodeType !== ELEMENT || isSilent(child)) continue;
			const name = child.nodeName.toUpperCase();
			if (name in NOTED) {
				add(element, run);
				run = "";
				found.push({
					element: child,
					parts: [notes[NOTED[name as keyof typeof NOTED]]],
				});
			} else if (BLOCKS.has(name)) {
				add(element, run);
				run = "";
				visit(child);
			} else run += inlineText(child);
		}
		add(element, run);
	};
	visit(root);
	return found;
}

function isSilent(node: TextNode): boolean {
	return (
		SILENT.has(node.nodeName.toUpperCase()) ||
		node.getAttribute?.("aria-hidden") === "true" ||
		// What the app writes around a model's text, as a digest's footers.
		node.getAttribute?.("data-unspoken") != null ||
		isMoment(node)
	);
}

/** A link whose text is only a moment, m:ss or h:mm:ss, as each paragraph
    of a video's transcript starts with: said aloud, it would only break the
    text. */
const MOMENT = /^\d{1,2}(:\d{2}){1,2}$/;

function isMoment(node: TextNode): boolean {
	return (
		node.nodeName.toUpperCase() === "A" &&
		MOMENT.test((node.textContent ?? "").trim())
	);
}

/** An inline element's text, without what is never read. */
function inlineText(node: TextNode): string {
	if (node.nodeType === TEXT) return node.textContent ?? "";
	if (node.nodeType !== ELEMENT || isSilent(node)) return "";
	// A line break keeps its words apart.
	if (node.nodeName.toUpperCase() === "BR") return " ";
	let text = "";
	for (const child of Array.from(node.childNodes)) text += inlineText(child);
	return text;
}

/** `text` in parts of whole sentences up to PART_LENGTH, where the browser
    can find the sentences, and a longer sentence in parts of whole words. */
export function split(text: string, lang?: string): string[] {
	if (text.length <= PART_LENGTH) return [text];
	const parts: string[] = [];
	let part = "";
	for (const sentence of sentences(text, lang)) {
		if (part && part.length + sentence.length > PART_LENGTH) {
			parts.push(part.trim());
			part = "";
		}
		if (sentence.length > PART_LENGTH) parts.push(...words(sentence));
		else part += sentence;
	}
	if (part.trim()) parts.push(part.trim());
	return parts;
}

function sentences(text: string, lang?: string): string[] {
	if (typeof Intl.Segmenter !== "function") return [text];
	let segmenter: Intl.Segmenter;
	try {
		segmenter = new Intl.Segmenter(lang, { granularity: "sentence" });
	} catch {
		segmenter = new Intl.Segmenter(undefined, { granularity: "sentence" });
	}
	return Array.from(segmenter.segment(text), ({ segment }) => segment);
}

/** A long sentence cut between words, each part up to PART_LENGTH unless a
    single word is longer. */
function words(sentence: string): string[] {
	const parts: string[] = [];
	let part = "";
	for (const word of sentence.trim().split(" ")) {
		if (part && part.length + 1 + word.length > PART_LENGTH) {
			parts.push(part);
			part = "";
		}
		part = part ? `${part} ${word}` : word;
	}
	if (part) parts.push(part);
	return parts;
}
