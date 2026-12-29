// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import type { Reason } from "../../lib/apiTypes";
import { setCatalog } from "../../lib/i18n";
import fr from "../../locales/fr.json";
import { sentence } from "./WhyDialog";

const ARTICLE = { id: 1, title: "A" };

const REASONS: Reason[] = [
	{ kind: "topic", raises: true, topic: { id: 1, name: "Security" } },
	{ kind: "topic", raises: false, topic: { id: 2, name: "Sport" } },
	{ kind: "source", raises: true, source: { id: 1, title: "Le Monde" } },
	{ kind: "source", raises: false, source: { id: 2, title: "Wired" } },
	{ kind: "title_only", raises: false },
	{ kind: "content", raises: true, articles: [ARTICLE, ARTICLE, ARTICLE] },
	{ kind: "content", raises: false, articles: [ARTICLE] },
	{ kind: "liked", raises: true, articles: [ARTICLE] },
	{ kind: "disliked", raises: false, articles: [ARTICLE] },
	{ kind: "content", raises: true, articles: [] },
];

test("each reason reads in plain words, counted", () => {
	expect(REASONS.map(sentence)).toEqual([
		"Matches Security",
		"Sport counts against it",
		"From Le Monde",
		"From Wired, which counts against it",
		"No readable text, which counts against it",
		"Similar to 3 articles that interested you",
		"Similar to an article you disliked",
		"Similar to an article you liked",
		"Similar to an article you disliked",
		"Its content fits your taste",
	]);
});

test("the reasons read in French with French plurals", () => {
	try {
		setCatalog("fr", fr);
		expect(REASONS.map(sentence)).toEqual([
			"Correspond à Security",
			"Sport joue en sa défaveur",
			"Source : Le Monde",
			"Source : Wired, ce qui joue en sa défaveur",
			"Pas de texte lisible, ce qui joue en sa défaveur",
			"Proche de 3 articles qui vous ont intéressé",
			"Proche d’un article que vous n’avez pas aimé",
			"Proche d’un article que vous avez aimé",
			"Proche d’un article que vous n’avez pas aimé",
			"Son contenu correspond à vos goûts",
		]);
	} finally {
		setCatalog("en", {});
	}
});
