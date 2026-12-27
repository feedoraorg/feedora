// SPDX-License-Identifier: AGPL-3.0-only

import type { SuggestionExample, TopicSuggestion } from "../../lib/apiTypes";

/** The most headlines a call reads (architecture §11.8). */
const MAX_HEADLINES = 300;

/** The headlines a call over `uncovered` stories reads: one per story. */
export function headlinesRead(uncovered: number): number {
	return Math.min(uncovered, MAX_HEADLINES);
}

/** The examples a card starts with unticked: the model's ✗ near misses. */
export function initiallyUnticked(suggestion: TopicSuggestion): Set<number> {
	return new Set(
		suggestion.examples
			.filter((example) => !example.belongs)
			.map((example) => example.item_id),
	);
}

/** A card's examples the reader left ticked. */
export function tickedExamples(
	suggestion: TopicSuggestion,
	unticked: ReadonlySet<number>,
): SuggestionExample[] {
	return suggestion.examples.filter(
		(example) => !unticked.has(example.item_id),
	);
}

/** The new topic Add creates from a card. */
export function topicFromCard(
	suggestion: TopicSuggestion,
	unticked: ReadonlySet<number>,
) {
	return {
		name: suggestion.name,
		description: suggestion.description,
		keywords: suggestion.keywords,
		examples: tickedExamples(suggestion, unticked).map(
			({ item_id, belongs }) => ({ item_id, belongs }),
		),
		suggestion_id: suggestion.id,
	};
}

/** The suggestion Review opens the editor on: only the ticked examples,
    which the preview shows marked. */
export function reviewed(
	suggestion: TopicSuggestion,
	unticked: ReadonlySet<number>,
): TopicSuggestion {
	return unticked.size
		? { ...suggestion, examples: tickedExamples(suggestion, unticked) }
		: suggestion;
}
