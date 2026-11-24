import { describe, expect, it } from "vitest";
import { digestParts } from "./sections";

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
