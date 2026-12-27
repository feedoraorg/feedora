// SPDX-License-Identifier: AGPL-3.0-only

import { describe, expect, test } from "vitest";
import type { TopicSuggestion } from "../../lib/apiTypes";
import {
	headlinesRead,
	initiallyUnticked,
	reviewed,
	tickedExamples,
	topicFromCard,
} from "./suggestionCards";

const SUGGESTION: TopicSuggestion = {
	id: 7,
	name: "Climat",
	description: "Le climat et la météo extrême.",
	keywords: "climat, canicule",
	examples: [
		{ item_id: 1, title: "Canicule en juin", belongs: true },
		{ item_id: 2, title: "Records de chaleur", belongs: true },
		{ item_id: 3, title: "Le prix du café", belongs: false },
	],
	tagged: 12,
	similar_to: null,
	automatic: false,
	created_at: "2026-11-22T08:00:00Z",
};

describe("a suggestion card", () => {
	test("reads one headline per story, up to 300", () => {
		expect(headlinesRead(42)).toBe(42);
		expect(headlinesRead(1200)).toBe(300);
	});

	test("starts with the model's ✗ unticked", () => {
		expect([...initiallyUnticked(SUGGESTION)]).toEqual([3]);
	});

	test("keeps its examples ticked until unticked", () => {
		expect(tickedExamples(SUGGESTION, new Set())).toEqual(SUGGESTION.examples);
		expect(
			tickedExamples(SUGGESTION, new Set([2])).map((e) => e.item_id),
		).toEqual([1, 3]);
	});

	test("adds the topic with the ticked examples and the suggestion", () => {
		expect(topicFromCard(SUGGESTION, new Set([3]))).toEqual({
			name: "Climat",
			description: "Le climat et la météo extrême.",
			keywords: "climat, canicule",
			examples: [
				{ item_id: 1, belongs: true },
				{ item_id: 2, belongs: true },
			],
			suggestion_id: 7,
		});
	});

	test("opens Review on the ticked examples only", () => {
		expect(reviewed(SUGGESTION, new Set())).toBe(SUGGESTION);
		expect(
			reviewed(SUGGESTION, new Set([1])).examples.map((e) => e.item_id),
		).toEqual([2, 3]);
	});
});
