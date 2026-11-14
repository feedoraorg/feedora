import { describe, expect, test } from "vitest";
import type { Settings } from "../../lib/apiTypes";
import {
	discussionBlocks,
	languageName,
	outputTag,
	sizeLabel,
	splitSummary,
} from "./summary";

describe("splitSummary", () => {
	test("splits the TL;DR from the key points", () => {
		expect(splitSummary("Short.\nTwo lines.\n\n- One\n-  Two \n")).toEqual({
			tldr: "Short.\nTwo lines.",
			points: ["One", "Two"],
		});
	});

	test("keeps another shape whole as the TL;DR", () => {
		expect(splitSummary("- One\n- Two")).toEqual({
			tldr: "- One\n- Two",
			points: [],
		});
		expect(splitSummary("Short.\n- One\nMore.")).toEqual({
			tldr: "Short.\n- One\nMore.",
			points: [],
		});
	});

	test("leaves out a point just started while streaming", () => {
		expect(splitSummary("Short.\n- One\n- ", { isPartial: true })).toEqual({
			tldr: "Short.",
			points: ["One"],
		});
		expect(splitSummary("Short.\n-", { isPartial: true })).toEqual({
			tldr: "Short.",
			points: [],
		});
	});

	test("shows a stream cut before its first point as the TL;DR", () => {
		expect(splitSummary("Short. Still wri")).toEqual({
			tldr: "Short. Still wri",
			points: [],
		});
		expect(splitSummary("Short.\n- On")).toEqual({
			tldr: "Short.",
			points: ["On"],
		});
	});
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
		}),
	).toBe("en");
});

test("languageName names a language as Settings does, as in a sentence", () => {
	expect(languageName("fr", "en")).toBe("French");
	expect(languageName("fr", "fr")).toBe("français");
	expect(languageName("pt-BR", "en")).toBe("Portuguese (Brazil)");
	expect(languageName("zh-Hant", "fr")).toBe("chinois (traditionnel)");
	expect(languageName("qaa", "en")).toBe("qaa");
});

describe("discussionBlocks", () => {
	test("groups the viewpoints and the corrections into lists", () => {
		expect(
			discussionBlocks(
				"- Most agree\n-  Some doubt \n\nCorrections and context:\n- It existed",
			),
		).toEqual([
			{ points: ["Most agree", "Some doubt"] },
			{ line: "Corrections and context:" },
			{ points: ["It existed"] },
		]);
	});

	test("keeps lines of another shape as they are", () => {
		expect(discussionBlocks("No comment says much.\nOnly jokes.")).toEqual([
			{ line: "No comment says much." },
			{ line: "Only jokes." },
		]);
	});

	test("leaves out a point that just started while streaming", () => {
		expect(discussionBlocks("- Most agree\n-", { isPartial: true })).toEqual([
			{ points: ["Most agree"] },
		]);
		expect(discussionBlocks("- ", { isPartial: true })).toEqual([]);
	});
});

test("sizeLabel gives the tokens, and the cost when it is known", () => {
	expect(sizeLabel({ tokens: 970838, cost: 0.488 }, "en-US")).toBe(
		"970,838 tokens · $0.49",
	);
	expect(sizeLabel({ tokens: 120000, cost: null }, "en-US")).toBe(
		"120,000 tokens",
	);
	expect(sizeLabel({ tokens: 1, cost: 0.0004 }, "en-US")).toBe(
		"1 token · $0.0004",
	);
});
