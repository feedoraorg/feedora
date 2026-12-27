// SPDX-License-Identifier: AGPL-3.0-only

import { describe, expect, it } from "vitest";
import {
	cleaned,
	type DigestPart,
	digestParts,
	grouped,
	isBrief,
	streamed,
} from "./sections";

const ARTICLES = new Set([3, 4, 7, 8]);

describe("digestParts", () => {
	it("gives the opening, then each story without its link", () => {
		const { parts, headlines } = digestParts(
			[
				"Une journée chargée.",
				"",
				"## Le budget",
				"Voté mardi.",
				"[Le Monde](feedora:item/3)",
				"",
				"## La grève",
				"Suivie. ([Libération](feedora:item/4))",
			].join("\n"),
			ARTICLES,
		);
		expect(parts).toEqual([
			{ kind: "text", markdown: "Une journée chargée." },
			{ kind: "story", markdown: "## Le budget\nVoté mardi.", id: 3 },
			{ kind: "story", markdown: "## La grève\nSuivie.", id: 4 },
		]);
		expect(headlines).toEqual([]);
	});

	it("lists the headlines apart, without the model's heading for them", () => {
		const { parts, headlines } = digestParts(
			[
				"## Le budget",
				"Voté. [Le Monde](feedora:item/3)",
				"",
				"## Autres titres",
				"- **Un séisme au Japon** — [NHK](feedora:item/7)",
				"- La Bourse monte : [Les Échos](feedora:item/8)",
			].join("\n"),
			ARTICLES,
		);
		expect(parts).toEqual([
			{ kind: "story", markdown: "## Le budget\nVoté.", id: 3 },
		]);
		expect(headlines).toEqual([
			{ title: "Un séisme au Japon", id: 7 },
			{ title: "La Bourse monte", id: 8 },
		]);
	});

	it("keeps as written a section without exactly one link of its own", () => {
		const twice = "## Deux\nA [x](feedora:item/3) et B [y](feedora:item/4).";
		const unknown = "## Ailleurs\nVu. [Z](feedora:item/99)";
		const none = "## Rien\nSans lien.";
		const { parts } = digestParts(
			[twice, unknown, none].join("\n\n"),
			ARTICLES,
		);
		expect(parts).toEqual([
			{ kind: "text", markdown: twice },
			{ kind: "text", markdown: unknown },
			{ kind: "text", markdown: none },
		]);
	});

	it("reads the app's own headline lines, their title unescaped", () => {
		const { parts, headlines } = digestParts(
			"## Le budget\nVoté. [Le Monde](feedora:item/3)\n\n- \\*\\*Gras\\*\\* \\[x\\] [·](feedora:item/7)",
			ARTICLES,
		);
		expect(parts).toEqual([
			{ kind: "story", markdown: "## Le budget\nVoté.", id: 3 },
		]);
		expect(headlines).toEqual([{ title: "**Gras** [x]", id: 7 }]);
	});

	it("keeps a list item with several links in its section", () => {
		const list = "- A et B : [x](feedora:item/3), [y](feedora:item/4)";
		const { parts, headlines } = digestParts(list, ARTICLES);
		expect(parts).toEqual([{ kind: "text", markdown: list }]);
		expect(headlines).toEqual([]);
	});
});

describe("cleaned", () => {
	it("gives every digest one shape", () => {
		expect(
			cleaned(
				[
					"# Le point",
					"**Une journée chargée, avec beaucoup de nouvelles importantes à lire aujourd’hui.**",
					"",
					"### **Le budget**",
					"Voté mardi.",
					"---",
					"",
					"**La grève:**",
					"Suivie.",
					"***",
					"- **Un séisme** — [NHK](feedora:item/7)",
					"```",
					"---",
					"```",
				].join("\n"),
			),
		).toBe(
			[
				"## Le point",
				"Une journée chargée, avec beaucoup de nouvelles importantes à lire aujourd’hui.",
				"",
				"## Le budget",
				"Voté mardi.",
				"",
				"## La grève",
				"Suivie.",
				"- **Un séisme** — [NHK](feedora:item/7)",
				"```",
				"---",
				"```",
			].join("\n"),
		);
	});

	it("splits the stories of a digest with other headings", () => {
		const { parts } = digestParts(
			"### La loi\nVotée.\n[Le Monde](feedora:item/3)\n\n---\n\n**La grève**\nSuivie. [Libé](feedora:item/4)",
			ARTICLES,
		);
		expect(parts).toEqual([
			{ kind: "story", markdown: "## La loi\nVotée.", id: 3 },
			{ kind: "story", markdown: "## La grève\nSuivie.", id: 4 },
		]);
	});
});

describe("streamed", () => {
	it("shows no link while the text is written, nor half a link", () => {
		expect(
			streamed(
				"## La loi\n[its source](feedora:item/3)\nVotée.\n\n## La grève\nSuivie.\n[Le Sou",
			),
		).toBe("## La loi\nVotée.\n\n## La grève\nSuivie.");
		expect(streamed("## La loi\nVotée. [Le Monde](feedora:item/3")).toBe(
			"## La loi\nVotée.",
		);
	});
});

describe("isBrief", () => {
	it("tells the model's brief from the app's own title line", () => {
		const { headlines } = digestParts(
			[
				"## La loi",
				"[Le Monde](feedora:item/3)",
				"Votée.",
				"",
				"- La grève a été très suivie mardi. [·](feedora:item/4)",
				"- **Gras** \\[x\\] [·](feedora:item/7)",
			].join("\n"),
			ARTICLES,
		);
		expect(headlines.map(({ title }) => title)).toEqual([
			"La grève a été très suivie mardi.",
			"Gras [x]",
		]);
		expect(
			isBrief("La grève a été très suivie mardi.", "Grève nationale"),
		).toBe(true);
		expect(isBrief("Gras [x]", "**Gras** [x]")).toBe(false);
		expect(isBrief("", "Grève")).toBe(false);
	});
});

describe("grouped", () => {
	const story = (id: number): DigestPart => ({
		kind: "story",
		markdown: `## S${id}`,
		id,
	});
	const text: DigestPart = { kind: "text", markdown: "Opening." };
	const headline = (id: number) => ({ title: `H${id}`, id });

	it("without themes, keeps the opening apart and the rest in one group", () => {
		const { intro, groups } = grouped([text, story(1)], [headline(2)], []);
		expect(intro).toEqual([text]);
		expect(groups).toEqual([
			{ theme: null, parts: [story(1)], headlines: [headline(2)] },
		]);
		// A digest of text alone has no group.
		expect(grouped([text], [], [])).toEqual({ intro: [text], groups: [] });
	});

	it("puts each theme's stories and headlines under it, then the rest", () => {
		const climate = { number: 1, name: "Climat", items: [3, 4, 9] };
		const budget = { number: 2, name: "Budget", items: [1, 2] };
		const loose: DigestPart = { kind: "text", markdown: "Ailleurs." };
		const { intro, groups } = grouped(
			[text, story(3), story(4), loose, story(1), story(5)],
			[headline(9), headline(2), headline(6)],
			[climate, budget],
		);
		expect(intro).toEqual([text]);
		expect(groups).toEqual([
			{
				theme: climate,
				parts: [story(3), story(4), loose],
				headlines: [headline(9)],
			},
			{ theme: budget, parts: [story(1)], headlines: [headline(2)] },
			{ theme: null, parts: [story(5)], headlines: [headline(6)] },
		]);
	});

	it("leaves out a theme with nothing left to show", () => {
		const gone = { number: 1, name: "Parti", items: [7] };
		const { groups } = grouped([story(1)], [], [gone]);
		expect(groups).toEqual([{ theme: null, parts: [story(1)], headlines: [] }]);
	});
});
