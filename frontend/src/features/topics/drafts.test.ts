// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import type { Topic, TopicSuggestion } from "../../lib/apiTypes";
import { dropDraft, keepDraft, openDraft, savedDraft } from "./drafts";

const TOPIC = {
	id: 7,
	name: "Space",
	description: "Rockets",
	keywords: "NASA",
} as Topic;

test("a new topic opens empty, then with the draft kept", () => {
	expect(openDraft()).toEqual(savedDraft());
	const draft = { ...savedDraft(), name: "Games", marks: new Map([[1, true]]) };
	keepDraft(undefined, savedDraft(), draft);
	expect(openDraft()).toBe(draft);
	dropDraft();
	expect(openDraft()).toEqual(savedDraft());
});

test("a topic's draft is its own, and one that changes nothing is not kept", () => {
	const base = savedDraft(TOPIC);
	keepDraft(TOPIC, base, { ...base, keywords: "NASA, ESA" });
	expect(openDraft(TOPIC).keywords).toBe("NASA, ESA");
	expect(openDraft()).toEqual(savedDraft());
	keepDraft(TOPIC, base, savedDraft(TOPIC));
	expect(openDraft(TOPIC)).toEqual(savedDraft(TOPIC));
});

test("a draft goes once the topic is saved differently elsewhere", () => {
	const base = savedDraft(TOPIC);
	keepDraft(TOPIC, base, { ...base, keywords: "NASA, ESA" });
	const renamed = { ...TOPIC, name: "Spaceflight" };
	expect(openDraft(renamed)).toEqual(savedDraft(renamed));
	// Gone for good, even if the old fields come back.
	expect(openDraft(TOPIC)).toEqual(savedDraft(TOPIC));
});

test("a draft of the old fields, kept after a refetch, isn't restored", () => {
	// Opened on "Space", renamed elsewhere while open, then closed unchanged.
	const base = savedDraft(TOPIC);
	const renamed = { ...TOPIC, name: "Spaceflight" };
	keepDraft(renamed, base, base);
	expect(openDraft(renamed)).toEqual(savedDraft(renamed));
});

const SUGGESTION = {
	id: 7,
	name: "Climat",
	description: "Le climat.",
	keywords: "CO2",
	examples: [
		{ item_id: 1, title: "A", belongs: true },
		{ item_id: 2, title: "B", belongs: false },
	],
} as TopicSuggestion;

test("a suggestion opens filled with its articles marked, its draft its own", () => {
	const opened = openDraft(SUGGESTION);
	expect(opened.name).toBe("Climat");
	expect([...opened.marks]).toEqual([
		[1, true],
		[2, false],
	]);
	// Unmarking one is kept; the topic of the same id keeps its own.
	const draft = { ...opened, marks: new Map([[1, true]]) };
	keepDraft(SUGGESTION, savedDraft(SUGGESTION), draft);
	expect(openDraft(SUGGESTION)).toBe(draft);
	expect(openDraft(TOPIC)).toEqual(savedDraft(TOPIC));
	// Closed unchanged, nothing is kept.
	keepDraft(SUGGESTION, savedDraft(SUGGESTION), savedDraft(SUGGESTION));
	expect(openDraft(SUGGESTION)).toEqual(savedDraft(SUGGESTION));
});

test("a suggestion reviewed again with other ticks starts over", () => {
	const draft = { ...openDraft(SUGGESTION), name: "Climat et énergie" };
	keepDraft(SUGGESTION, savedDraft(SUGGESTION), draft);
	const fewer = { ...SUGGESTION, examples: SUGGESTION.examples.slice(0, 1) };
	expect(openDraft(fewer)).toEqual(savedDraft(fewer));
});
