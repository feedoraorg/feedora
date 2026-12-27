// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import {
	appLanguages,
	byLanguage,
	languageOf,
	parseVoices,
	previewText,
	voiceFor,
} from "./voices";

const voice = (name: string, lang: string) => ({
	voiceURI: `uri-${name}`,
	name,
	lang,
});

test("a voice belongs to the first part of its tag", () => {
	expect(languageOf("fr-CA")).toBe("fr");
	expect(languageOf("en_US")).toBe("en");
	expect(languageOf("DE")).toBe("de");
	expect(languageOf("")).toBe("");
});

test("voices are grouped by language, each sorted by name", () => {
	const voices = [
		voice("Thomas", "fr-FR"),
		voice("Amélie", "fr-CA"),
		voice("Samantha", "en-US"),
		voice("Nameless", ""),
	];
	expect(
		[...byLanguage(voices)].map(([language, list]) => [
			language,
			list.map(({ name }) => name),
		]),
	).toEqual([
		["fr", ["Amélie", "Thomas"]],
		["en", ["Samantha"]],
	]);
});

test("only the app's languages are offered: English, the interface's and the output language", () => {
	expect(appLanguages("en", undefined)).toEqual(["en"]);
	expect(appLanguages("fr", "fr")).toEqual(["en", "fr"]);
	expect(appLanguages("fr", "pt-BR")).toEqual(["en", "fr", "pt"]);
	expect(appLanguages("zh-Hant", "zh-Hans")).toEqual(["en", "zh"]);
	expect(appLanguages("en", "ja")).toEqual(["en", "ja"]);
	const voices = [
		voice("Thomas", "fr-FR"),
		voice("Anna", "de-DE"),
		voice("Samantha", "en-US"),
		voice("Luciana", "pt-BR"),
	];
	expect([...byLanguage(voices, appLanguages("fr", "pt-BR")).keys()]).toEqual([
		"fr",
		"en",
		"pt",
	]);
	expect([...byLanguage(voices, ["en"]).keys()]).toEqual(["en"]);
});

test("the voice chosen for a language reads its texts, while the browser has it", () => {
	const voices = [voice("Thomas", "fr-FR"), voice("Amélie", "fr-CA")];
	const chosen = { fr: "uri-Amélie" };
	expect(voiceFor("fr-FR", voices, chosen)?.name).toBe("Amélie");
	expect(voiceFor("en", voices, chosen)).toBeUndefined();
	expect(voiceFor("fr", voices, { fr: "uri-Gone" })).toBeUndefined();
	expect(voiceFor("", voices, chosen)).toBeUndefined();
});

test("stored choices are read safely", () => {
	expect(parseVoices('{"fr":"uri-Thomas","en":3}')).toEqual({
		fr: "uri-Thomas",
	});
	expect(parseVoices("not json")).toEqual({});
	expect(parseVoices('["uri"]')).toEqual({});
	expect(parseVoices(null)).toEqual({});
});

test("a preview says the language's name and today's date in it", () => {
	const now = new Date(2026, 10, 20);
	expect(previewText("fr", now)).toBe("français. vendredi 20 novembre 2026.");
	expect(previewText("en", now)).toBe("English. Friday, November 20, 2026.");
});
