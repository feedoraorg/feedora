// SPDX-License-Identifier: AGPL-3.0-only

import type { OutputLanguage } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import type { Option } from "../../ui/Option";

/** The 20 languages current models handle best, which the select offers
    (product §6). */
export const OUTPUT_LANGUAGES = [
	"ar",
	"zh-Hans",
	"zh-Hant",
	"cs",
	"nl",
	"en",
	"fr",
	"de",
	"hi",
	"id",
	"it",
	"ja",
	"ko",
	"pl",
	"pt",
	"ru",
	"es",
	"sv",
	"tr",
	"vi",
] as const;

// As the server takes a tag: a language, then an optional script and region.
const TAG = /^[a-z]{2,3}(-[A-Z][a-z]{3})?(-([A-Z]{2}|[0-9]{3}))?$/;
// Codes that exist but name no language, script or region.
const UNKNOWN = new Set(["und", "Zzzz", "ZZ"]);

function names(language: string, type: Intl.DisplayNamesType) {
	return new Intl.DisplayNames(language, {
		type,
		fallback: "none",
		languageDisplay: "standard",
	});
}

/** A name as a menu shows it, its first letter capital: French names
    languages in lower case. */
function capitalized(name: string, language: string): string {
	return name.charAt(0).toLocaleUpperCase(language) + name.slice(1);
}

/** "Same as interface", naming the language it follows, the 20 languages
    named in the interface language `language` and sorted, then "Other
    language…". Same as interface follows the interface language
    setting; on Automatic, the language a browser saved last
    (`automaticLanguage`), which may not be the one shown here. */
export function outputLanguageOptions(
	language: string,
	interfaceSetting: string,
	automaticLanguage: string | null,
): Option<string>[] {
	const named = names(language, "language");
	const options = OUTPUT_LANGUAGES.map((tag) => ({
		id: tag,
		label: capitalized(named.of(tag) ?? tag, language),
	})).sort((a, b) => a.label.localeCompare(b.label, language));
	const followed =
		interfaceSetting === "auto"
			? (automaticLanguage ?? language)
			: interfaceSetting;
	return [
		{
			id: "interface",
			label: t("models.sameAsInterface", {
				language: capitalized(named.of(followed) ?? followed, language),
			}),
		},
		...options,
		{ id: "other", label: t("models.otherLanguage") },
	];
}

/** A typed BCP 47 code as the canonical tag with its English name, for the
    prompts, and its `label` in the interface language `language`; null when
    it names no known language. */
export function languageOf(
	code: string,
	language: string,
): (OutputLanguage & { label: string }) | null {
	let tag: string;
	try {
		[tag = ""] = Intl.getCanonicalLocales(code.trim());
	} catch {
		return null;
	}
	if (!TAG.test(tag)) return null;
	const locale = new Intl.Locale(tag);
	const parts: [string | undefined, Intl.DisplayNamesType][] = [
		[locale.language, "language"],
		[locale.script, "script"],
		[locale.region, "region"],
	];
	for (const [part, type] of parts) {
		if (part === undefined) continue;
		if (UNKNOWN.has(part) || !names("en", type).of(part)) return null;
	}
	const name = names("en", "language").of(tag);
	const label = names(language, "language").of(tag);
	return name && label
		? { tag, name, label: capitalized(label, language) }
		: null;
}
