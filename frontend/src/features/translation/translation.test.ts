// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import type { ArticleTranslation, Item } from "../../lib/apiTypes";
import {
	firstChoice,
	isOwn,
	offersTranslation,
	shownTranslation,
	withPart,
	writingDirection,
	writtenSoFar,
} from "./translation";

const item = (lang: string | null) => ({ lang }) as Item;

test("Translate is offered for another language or none", () => {
	expect(offersTranslation(item("de"), "fr")).toBe(true);
	expect(offersTranslation(item(null), "fr")).toBe(true);
	expect(offersTranslation(item("fr-CA"), "fr")).toBe(false);
	expect(offersTranslation(item("zh-Hant"), "zh-Hans")).toBe(false);
});

const translation = (lang: string) => ({ lang }) as ArticleTranslation;

test("the chosen translation shows, else the newest, never with the original", () => {
	const both = [translation("fr"), translation("en")];
	expect(shownTranslation(both, undefined)?.lang).toBe("fr");
	expect(shownTranslation(both, "en")?.lang).toBe("en");
	expect(shownTranslation(both, null)).toBeNull();
	expect(shownTranslation([], undefined)).toBeNull();
});

test("a translation being written shows its runs, then the batch, without its title", () => {
	expect(writtenSoFar([], "# Le titre\n\nPremier")).toBe("Premier");
	expect(writtenSoFar([], "# Le ti")).toBe("");
	const parts = [
		{ index: 0, text: "Premier.", title: "Le titre" },
		{ index: 1, text: "\n```\ncode\n```\n" },
	];
	expect(writtenSoFar(parts, "Dernier")).toBe(
		"Premier.\n\n```\ncode\n```\n\nDernier",
	);
});

test("Translate to… starts on the last pick, else the output language, never the article's own", () => {
	expect(firstChoice("de", "en", "fr")).toBe("de");
	expect(firstChoice(null, "en", "fr")).toBe("en");
	expect(firstChoice("fr", "en", "fr-CA")).toBe("en");
	expect(firstChoice(null, "en", "en-GB")).toBeNull();
	expect(firstChoice("en", "en", "en")).toBeNull();
	expect(firstChoice(null, "en", null)).toBe("en");
	expect(firstChoice(null, null, "fr")).toBeNull();
});

test("an article's own language is its primary one", () => {
	expect(isOwn("fr", "fr-CA")).toBe(true);
	expect(isOwn("pt-BR", "pt")).toBe(true);
	expect(isOwn("de", "fr")).toBe(false);
	expect(isOwn("de", null)).toBe(false);
});

test("a run written again replaces the one shown, in order", () => {
	const shown = [
		{ index: 0, text: "a" },
		{ index: 2, text: "c" },
	];
	expect(withPart(shown, { index: 1, text: "b" })).toEqual([
		{ index: 0, text: "a" },
		{ index: 1, text: "b" },
		{ index: 2, text: "c" },
	]);
	expect(withPart(shown, { index: 0, text: "A", title: "T" })[0]).toEqual({
		index: 0,
		text: "A",
		title: "T",
	});
});

test("a translation is written in its language's direction", () => {
	expect(writingDirection("ar")).toBe("rtl");
	expect(writingDirection("fa-IR")).toBe("rtl");
	expect(writingDirection("he")).toBe("rtl");
	expect(writingDirection("fr")).toBe("ltr");
	expect(writingDirection("zh-Hant")).toBe("ltr");
});
