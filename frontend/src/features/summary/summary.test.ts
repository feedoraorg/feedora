// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import type { Settings } from "../../lib/apiTypes";
import {
	languageName,
	outputTag,
	separatedBlocks,
	sizeLabel,
	streamedMarkdown,
	summaryMarkdown,
} from "./summary";

test("summaryMarkdown is the TL;DR, then its points as a list", () => {
	expect(
		summaryMarkdown({ tldr: "Short.\nTwo lines.", points: ["**One**", "Two"] }),
	).toBe("Short.\nTwo lines.\n\n- **One**\n- Two");
	expect(summaryMarkdown({ tldr: "Only this.", points: [] })).toBe(
		"Only this.",
	);
});

test("streamedMarkdown leaves out a point that just started", () => {
	expect(streamedMarkdown("Short.\n- One\n- ")).toBe("Short.\n- One");
	expect(streamedMarkdown("- Most agree\n*")).toBe("- Most agree");
	expect(streamedMarkdown("-")).toBe("");
	expect(streamedMarkdown("- Most **agr")).toBe("- Most **agr");
});

test("outputTag follows the output language, else the interface's", () => {
	// Only the two languages count.
	const settings = { interface_language: "en" } as Settings;
	expect(outputTag(undefined)).toBeUndefined();
	expect(
		outputTag({
			...settings,
			ai_output_language: { tag: "pt-BR", name: "Portuguese (Brazil)" },
		}),
	).toBe("pt-BR");
	expect(
		outputTag({
			...settings,
			ai_output_language: "interface",
			interface_language: "fr",
		}),
	).toBe("fr");
	expect(
		outputTag({
			...settings,
			ai_output_language: "interface",
			interface_language: "auto",
			automatic_language: null,
		}),
	).toBe("en");
	expect(
		outputTag({
			...settings,
			ai_output_language: "interface",
			interface_language: "auto",
			automatic_language: "fr",
		}),
	).toBe("fr");
});

test("languageName names a language as Settings does, as in a sentence", () => {
	expect(languageName("fr", "en")).toBe("French");
	expect(languageName("fr", "fr")).toBe("français");
	expect(languageName("pt-BR", "en")).toBe("Portuguese (Brazil)");
	expect(languageName("zh-Hant", "fr")).toBe("chinois (traditionnel)");
	expect(languageName("qaa", "en")).toBe("qaa");
});

test("sizeLabel gives the tokens, and the cost when it is known", () => {
	expect(sizeLabel({ tokens: 970838, cost: 0.488 }, "en-US")).toBe(
		"970,838 tokens, $0.49",
	);
	expect(sizeLabel({ tokens: 120000, cost: null }, "en-US")).toBe(
		"120,000 tokens",
	);
	expect(sizeLabel({ tokens: 1, cost: 0.0004 }, "en-US")).toBe(
		"1 token, $0.0004",
	);
});

test("separatedBlocks keeps a line after a list out of its last point", () => {
	expect(
		separatedBlocks("- Most agree\n- Some doubt\nCorrections:\n- It existed"),
	).toBe("- Most agree\n- Some doubt\n\nCorrections:\n- It existed");
	expect(separatedBlocks("1. One\n**Context:**\n* Two")).toBe(
		"1. One\n\n**Context:**\n* Two",
	);
	// Nested points, continued points and paragraphs stay as they are.
	const kept = "Short.\nStill.\n\n- One\n  - nested\n  more\n- Two";
	expect(separatedBlocks(kept)).toBe(kept);
});

test("separatedBlocks leaves code alone and closes a code block left open", () => {
	const code = "```\n- a\nb\n```\n- Done";
	expect(separatedBlocks(code)).toBe(code);
	expect(separatedBlocks("- Run:\n```\n```")).toBe("- Run:\n\n```\n```");
	expect(separatedBlocks("~~~~\n- a\n~~~\nb")).toBe("~~~~\n- a\n~~~\nb\n~~~~");
	expect(separatedBlocks("- One\r\nAfter")).toBe("- One\n\nAfter");
});
