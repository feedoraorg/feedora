// SPDX-License-Identifier: AGPL-3.0-only

// The article body's text as anchor.ts reads it, and the way back from its
// offsets to ranges of the page and from the page's points to its offsets.

import { indexText, positionOf, type TextIndex } from "./anchor";

/** The body's text and the text nodes it was read from. */
export type BodyText = {
	index: TextIndex;
	nodes: Text[];
	/** Each node's place in `nodes`. */
	places: Map<Node, number>;
};

// The text of controls inside the body is not the article's: code blocks'
// Copy buttons, media cards, players, a description card's name.
const SKIPPED =
	"button, [data-media-card], [aria-hidden='true'], iframe, [data-alt], [data-added]";

export function readBody(root: Element): BodyText {
	const nodes: Text[] = [];
	const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
		acceptNode: (node) =>
			node.parentElement?.closest(SKIPPED)
				? NodeFilter.FILTER_REJECT
				: NodeFilter.FILTER_ACCEPT,
	});
	for (let node = walker.nextNode(); node; node = walker.nextNode())
		nodes.push(node as Text);
	return {
		index: indexText(nodes.map((node) => node.data)),
		nodes,
		places: new Map(nodes.map((node, place) => [node, place])),
	};
}

/** The page's range of the text from `start` to `end` (end > start). */
export function rangeOf(body: BodyText, start: number, end: number): Range {
	const { index, nodes } = body;
	const range = document.createRange();
	const first = nodes[index.part[start] ?? 0];
	const last = nodes[index.part[end - 1] ?? 0];
	if (first && last) {
		range.setStart(first, index.offset[start] ?? 0);
		range.setEnd(last, (index.offset[end - 1] ?? 0) + 1);
		// A pair of surrogates is one character to the page.
		const code = last.data.charCodeAt(range.endOffset - 1);
		if (code >= 0xd800 && code <= 0xdbff)
			range.setEnd(last, range.endOffset + 1);
	}
	return range;
}

/** The offset in the text of a point of the page: the first character at or
    after it. */
function offsetOf(body: BodyText, container: Node, offset: number): number {
	const place = body.places.get(container);
	if (place !== undefined) return positionOf(body.index, place, offset);
	// A point between elements or in skipped text: the first node after it.
	const point = document.createRange();
	point.setStart(container, offset);
	let low = 0;
	let high = body.nodes.length;
	while (low < high) {
		const middle = (low + high) >>> 1;
		const node = body.nodes[middle];
		if (node && point.comparePoint(node, 0) < 0) low = middle + 1;
		else high = middle;
	}
	return positionOf(body.index, low, 0);
}

/** The text offsets the selection covers inside `root`, clipped to it; null
    for none or a collapsed one. */
export function selectedOffsets(
	root: Element,
	body: BodyText,
): [number, number] | null {
	const selection = getSelection();
	if (!selection || selection.isCollapsed || selection.rangeCount === 0)
		return null;
	const range = selection.getRangeAt(0);
	if (!range.intersectsNode(root)) return null;
	const inside = document.createRange();
	inside.selectNodeContents(root);
	const startsBefore =
		range.compareBoundaryPoints(Range.START_TO_START, inside) < 0;
	const endsAfter = range.compareBoundaryPoints(Range.END_TO_END, inside) > 0;
	const start = startsBefore
		? 0
		: offsetOf(body, range.startContainer, range.startOffset);
	const end = endsAfter
		? body.index.text.length
		: offsetOf(body, range.endContainer, range.endOffset);
	return end > start ? [start, end] : null;
}

/** The point of the page under `x`, `y`, where the browser can tell. */
export function pointAt(
	x: number,
	y: number,
): { node: Node; offset: number } | null {
	if (document.caretPositionFromPoint) {
		const caret = document.caretPositionFromPoint(x, y);
		return caret ? { node: caret.offsetNode, offset: caret.offset } : null;
	}
	// Safari before 18.4.
	const caret = (
		document as Document & {
			caretRangeFromPoint?: (x: number, y: number) => Range | null;
		}
	).caretRangeFromPoint?.(x, y);
	return caret
		? { node: caret.startContainer, offset: caret.startOffset }
		: null;
}
