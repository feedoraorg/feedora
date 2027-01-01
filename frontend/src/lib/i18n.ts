// SPDX-License-Identifier: AGPL-3.0-only

import en from "../locales/en.json";
import type { Settings } from "./apiTypes";

export type MessageKey = keyof typeof en;

// The interface language's messages, English for any it lacks.
let messages: Record<MessageKey, string> & Record<string, string> = en;
// The interface language, which lists and plurals follow.
let catalogLanguage = "en";

/** The interface languages: one catalog each in locales/, by the AI output
    language's tags (features/ai/outputLanguage.ts). */
export const LANGUAGES = [
	"ar",
	"cs",
	"de",
	"en",
	"es",
	"fr",
	"hi",
	"id",
	"it",
	"ja",
	"ko",
	"nl",
	"pl",
	"pt",
	"ru",
	"sv",
	"tr",
	"vi",
	"zh-Hans",
	"zh-Hant",
] as const;
export type Language = (typeof LANGUAGES)[number];

/** The languages written right to left. */
const RIGHT_TO_LEFT: readonly string[] = ["ar"];

/** The page's direction in `language`. */
export function directionOf(language: string): "rtl" | "ltr" {
	return RIGHT_TO_LEFT.includes(language) ? "rtl" : "ltr";
}

function isLanguage(code: string): code is Language {
	return (LANGUAGES as readonly string[]).includes(code);
}

/** The catalog a browser language tag reads best: its language with its
    likely script when a catalog has that (zh-TW and zh-HK are zh-Hant, zh
    and zh-CN zh-Hans), else its language (pt-PT is pt). */
function catalogOf(tag: string): Language | null {
	let locale: Intl.Locale;
	try {
		locale = new Intl.Locale(tag).maximize();
	} catch {
		return null;
	}
	const scripted = `${locale.language}-${locale.script}`;
	if (isLanguage(scripted)) return scripted;
	return isLanguage(locale.language) ? locale.language : null;
}

/** The interface language for the setting: the chosen one, or on "auto" the
    first of the browser's languages that has a catalog, else English. */
export function interfaceLanguage(
	setting: string,
	browser: readonly string[],
): Language {
	if (isLanguage(setting)) return setting;
	for (const tag of browser) {
		const code = catalogOf(tag);
		if (code) return code;
	}
	return "en";
}

/** Writes the interface in `language` from now on, with `catalog`'s messages
    and English for any it lacks. */
export function setCatalog(language: string, catalog: Record<string, string>) {
	messages = { ...en, ...catalog };
	catalogLanguage = language;
	pluralRules = new Intl.PluralRules(language);
}

type Values = Record<string, string | number>;

// How a message's numbers are written; plain digits until the app says.
let numbers: Intl.NumberFormat | undefined;

/** Writes the numbers of messages as `locale` does from now on. */
export function setNumberLocale(locale: string) {
	numbers = new Intl.NumberFormat(locale);
}

/** Fills the `{name}` placeholders of a message, a number in the regional
    format's digits; unknown ones stay visible. */
export function format(message: string, values: Values): string {
	return message.replace(/\{(\w+)\}/g, (placeholder, name: string) => {
		if (!Object.hasOwn(values, name)) return placeholder;
		const value = values[name];
		return typeof value === "number" && numbers
			? numbers.format(value)
			: String(value);
	});
}

export function hasMessage(key: string): key is MessageKey {
	return Object.hasOwn(messages, key);
}

/** The UI string for `key`, with its placeholders filled from `values`. */
export function t(key: MessageKey, values: Values = {}): string {
	return format(messages[key], values);
}

/** Sentences written one after the other, as the interface language joins
    them: with a space, or none in Chinese and Japanese. Empty parts, such as
    an optional sentence that doesn't apply, are left out. */
export function sentences(
	...parts: (string | false | null | undefined)[]
): string {
	const [first = "", ...rest] = parts.filter((part): part is string =>
		Boolean(part),
	);
	return rest.reduce(
		(joined, next) => t("sentences.join", { first: joined, next }),
		first,
	);
}

/** Names listed as the interface language writes them: "A, B and C". */
export function listOf(names: readonly string[]): string {
	return new Intl.ListFormat(catalogLanguage, { type: "conjunction" }).format(
		names,
	);
}

/** The keys of counted messages: each has `<key>.other`, and `<key>.one`
    or any other plural category the language uses. */
export type PluralKey = {
	[K in MessageKey]: K extends `${infer Key}.other` ? Key : never;
}[MessageKey];

// The interface language's plural rules; English until it changes.
let pluralRules = new Intl.PluralRules("en");

/** The counted message `key` for `count`, in the form the interface
    language's plural rules choose (`.one`, `.other`…; French says "0 article"
    where English says "0 articles"), else `.other`. `{count}` is `count`
    unless `values` gives it, such as formatted for the region. */
export function plural(key: PluralKey, count: number, values: Values = {}) {
	const form = `${key}.${pluralRules.select(count)}`;
	return format(hasMessage(form) ? messages[form] : messages[`${key}.other`], {
		count,
		...values,
	});
}

/** The user's choice of regional format and time format: "auto" takes it
    from the browser. */
export type LocaleChoice = Pick<Settings, "region" | "hour_cycle">;

/** Both parts from the browser. */
export const AUTO_LOCALE: LocaleChoice = { region: "auto", hour_cycle: "auto" };

/** The locale dates and numbers are written in: the interface `language`
    with a region and an hour cycle, such as en-FR-u-hc-h23 for an English
    interface in France ("10 Nov 2026, 10:36"). Each comes from `choice`, or
    on "auto" from the `browser`'s language:
    - the region is the browser language's, or its likely one ("fr" gives
      France); for an invalid one, the interface language's likely region;
    - the hour cycle is the browser's own while the region is automatic, else
      the region's usual one, read from the region's main language (Brazil
      gives Portuguese, 24-hour), since `Intl` has no English data for many
      regions. Without data, dates keep the language's own order. */
export function formatLocale(
	language: string,
	choice: LocaleChoice,
	browser: string,
): string {
	const fromBrowser = choice.region === "auto" ? regionOf(browser) : undefined;
	const region =
		choice.region === "auto"
			? (fromBrowser ?? regionOf(language))
			: choice.region;
	const hourCycle =
		choice.hour_cycle !== "auto"
			? choice.hour_cycle
			: hourCycleOf(fromBrowser ? browser : region && regionLocale(region));
	try {
		return new Intl.Locale(language, { region, hourCycle }).toString();
	} catch {
		// Not a language tag: the interface language alone.
		return language;
	}
}

/** The region a language tag names, or its likely one. */
function regionOf(tag: string): string | undefined {
	try {
		return new Intl.Locale(tag).maximize().region;
	} catch {
		return undefined;
	}
}

/** The region's main language with the region, such as pt-BR. Without the
    likely script: en-Latn-GB reads as 12-hour where en-GB is 24-hour. */
function regionLocale(region: string): string | undefined {
	try {
		const { language } = new Intl.Locale("und", { region }).maximize();
		return `${language}-${region}`;
	} catch {
		return undefined;
	}
}

function hourCycleOf(tag: string | undefined) {
	if (!tag) return undefined;
	try {
		return new Intl.DateTimeFormat(tag, { hour: "numeric" }).resolvedOptions()
			.hourCycle;
	} catch {
		return undefined;
	}
}
