import { expect, test } from "vitest";
import { LANGUAGES } from "../../lib/i18n";
import {
	appLanguages,
	byLanguage,
	languageOf,
	parseRate,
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

test("only the app's languages are offered: the interface ones and the output language", () => {
	expect(appLanguages(undefined)).toEqual([...LANGUAGES]);
	expect(appLanguages("fr")).toEqual([...LANGUAGES]);
	expect(appLanguages("pt-BR")).toEqual([...LANGUAGES, "pt"]);
	expect(appLanguages("zh-Hans")).toEqual([...LANGUAGES, "zh"]);
	const voices = [
		voice("Thomas", "fr-FR"),
		voice("Anna", "de-DE"),
		voice("Samantha", "en-US"),
		voice("Luciana", "pt-BR"),
	];
	expect([...byLanguage(voices, appLanguages("pt-BR")).keys()]).toEqual([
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

test("stored choices and rates are read safely", () => {
	expect(parseVoices('{"fr":"uri-Thomas","en":3}')).toEqual({
		fr: "uri-Thomas",
	});
	expect(parseVoices("not json")).toEqual({});
	expect(parseVoices('["uri"]')).toEqual({});
	expect(parseVoices(null)).toEqual({});
	expect(parseRate("1.3")).toBe(1.3);
	expect(parseRate("1.75")).toBe(1.75);
	expect(parseRate("0.8")).toBe(0.8);
	expect(parseRate("2")).toBe(2);
	expect(parseRate("0.5")).toBe(1);
	expect(parseRate("3")).toBe(1);
	expect(parseRate("fast")).toBe(1);
	expect(parseRate(null)).toBe(1);
});

test("a preview says the language's name and today's date in it", () => {
	const now = new Date(2026, 10, 20);
	expect(previewText("fr", now)).toBe("français. vendredi 20 novembre 2026.");
	expect(previewText("en", now)).toBe("English. Friday, November 20, 2026.");
});
