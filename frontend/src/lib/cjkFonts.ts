// SPDX-License-Identifier: AGPL-3.0-only

import { useEffect, useMemo } from "react";

/** The Chinese, Japanese and Korean fonts, one CSS file each. Their
    @font-face rules are 30 KB gzipped per language, so they stay out of the
    main CSS and load the first time a page shows text in that language. */
export type CjkLanguage = "ja" | "ko" | "zh-Hans" | "zh-Hant";

const FILES: Record<CjkLanguage, () => Promise<unknown>> = {
	ja: () => import("../styles/cjk/ja.css"),
	ko: () => import("../styles/cjk/ko.css"),
	"zh-Hans": () => import("../styles/cjk/zh-Hans.css"),
	"zh-Hant": () => import("../styles/cjk/zh-Hant.css"),
};

// The language's script, as Intl.Locale's likely subtags give it.
const SCRIPTS: Record<string, CjkLanguage> = {
	Jpan: "ja",
	Kore: "ko",
	Hans: "zh-Hans",
	Hant: "zh-Hant",
};

/** The CJK fonts a language is written with, by its likely script, or null:
    `ja`, `zh-TW` (Traditional), but not `fr`. */
export function cjkOfLanguage(lang: string): CjkLanguage | null {
	try {
		const { script } = new Intl.Locale(lang).maximize();
		return (script && SCRIPTS[script]) || null;
	} catch {
		return null;
	}
}

const CJK = /[\p{sc=Han}\p{sc=Hiragana}\p{sc=Katakana}\p{sc=Hangul}]/u;
const KANA = /[\p{sc=Hiragana}\p{sc=Katakana}]/u;
const HANGUL = /\p{sc=Hangul}/u;

/** The CJK font a text needs, or null when it has no CJK characters. The
    declared language picks it (`zh-TW` is Traditional Chinese), else the
    text: kana means Japanese, hangul Korean and Han alone Chinese, written
    Simplified. */
export function cjkLanguage(
	text: string,
	lang?: string | null,
): CjkLanguage | null {
	if (!CJK.test(text)) return null;
	// Else, or for a tag that isn't one, the text decides.
	const declared = lang && cjkOfLanguage(lang);
	if (declared) return declared;
	if (KANA.test(text)) return "ja";
	if (HANGUL.test(text)) return "ko";
	return "zh-Hans";
}

// The languages loaded on this device before, loaded again at startup.
export const CJK_FONTS_KEY = "feedora.cjkFonts";
const requested = new Set<CjkLanguage>();
const loaded = new Set<CjkLanguage>();

/** Loads a language's fonts once, and remembers it on this device. */
export function loadCjkFonts(language: CjkLanguage) {
	if (requested.has(language)) return;
	requested.add(language);
	FILES[language]().then(
		() => {
			loaded.add(language);
			try {
				localStorage.setItem(CJK_FONTS_KEY, JSON.stringify([...loaded]));
			} catch {
				// Storage is off: the next visit loads it on use again.
			}
		},
		// Offline: the next text in the language tries again.
		() => requested.delete(language),
	);
}

/** Loads the languages this device used before, so that their text shows
    in Noto from the first paint. */
export function loadRememberedCjkFonts() {
	let remembered: unknown;
	try {
		remembered = JSON.parse(localStorage.getItem(CJK_FONTS_KEY) ?? "[]");
	} catch {
		return;
	}
	if (!Array.isArray(remembered)) return;
	for (const language of remembered) {
		if (Object.hasOwn(FILES, language)) loadCjkFonts(language);
	}
}

/** The CJK language of a text shown on the page, for its `data-cjk`
    attribute, after loading its fonts. */
export function useCjkFont(
	text: string,
	lang?: string | null,
): CjkLanguage | undefined {
	const language = useMemo(() => cjkLanguage(text, lang), [text, lang]);
	useEffect(() => {
		if (language) loadCjkFonts(language);
	}, [language]);
	return language ?? undefined;
}
