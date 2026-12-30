// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import {
	languageOf,
	OUTPUT_LANGUAGES,
	outputLanguageOptions,
} from "./outputLanguage";

test("offers the 20 languages models handle best", () => {
	expect(OUTPUT_LANGUAGES).toHaveLength(20);
	expect(OUTPUT_LANGUAGES).toEqual(
		expect.arrayContaining(["en", "fr", "de", "ja", "zh-Hant"]),
	);
	// Every tag names a language and is as the server takes it.
	for (const tag of OUTPUT_LANGUAGES)
		expect(languageOf(tag, "en")?.tag).toBe(tag);
});

test("names them in the interface language, sorted, after Same as interface", () => {
	const options = outputLanguageOptions("fr", "fr", null);
	expect(options[0]).toEqual({
		id: "interface",
		label: "Same as interface (Français)",
	});
	// On Automatic, the one the server follows, else the one shown; else the
	// one chosen.
	expect(outputLanguageOptions("fr", "auto", null)[0]?.label).toBe(
		"Same as interface (Français)",
	);
	expect(outputLanguageOptions("fr", "auto", "en")[0]?.label).toBe(
		"Same as interface (Anglais)",
	);
	expect(outputLanguageOptions("fr", "en", "ja")[0]?.label).toBe(
		"Same as interface (Anglais)",
	);
	expect(options.at(-1)).toEqual({ id: "other", label: "Other language…" });
	const labels = options.slice(1, -1).map((option) => option.label);
	expect(labels).toEqual(labels.toSorted((a, b) => a.localeCompare(b, "fr")));
	expect(options.find((option) => option.id === "zh-Hans")?.label).toBe(
		"Chinois (simplifié)",
	);
});

test("reads a typed code as a canonical tag with its English name", () => {
	expect(languageOf("nl", "fr")).toEqual({
		tag: "nl",
		name: "Dutch",
		label: "Néerlandais",
	});
	expect(languageOf(" PT-br ", "en")).toEqual({
		tag: "pt-BR",
		name: "Portuguese (Brazil)",
		label: "Portuguese (Brazil)",
	});
	expect(languageOf("es-419", "en")?.tag).toBe("es-419");
	expect(languageOf("zh-hans", "en")?.tag).toBe("zh-Hans");
});

test("refuses codes without a name or that the server wouldn't take", () => {
	for (const code of [
		"",
		"x",
		"qaa",
		"nl-ZZ",
		"nl-QQ",
		"und",
		"de-1996",
		"en-US-u-hc-h23",
		"e n",
		"fr-Zzzz",
	]) {
		expect(languageOf(code, "en"), code).toBeNull();
	}
});
