import { expect, test } from "vitest";
import type { ArticleTranslation, Item } from "../../lib/apiTypes";
import {
	offersTranslation,
	shownTranslation,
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
