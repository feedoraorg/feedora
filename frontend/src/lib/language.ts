// SPDX-License-Identifier: AGPL-3.0-only

import { cjkOfLanguage, loadCjkFonts } from "./cjkFonts";
import {
	directionOf,
	interfaceLanguage,
	LANGUAGES,
	type Language,
	setCatalog,
} from "./i18n";

/** The storage key of this device's copy of the interface language setting. */
const LANGUAGE_KEY = "feedora.language";

/** The interface language setting this device last saw ("auto" or a code). */
export function storedLanguage(): string | null {
	try {
		const stored = localStorage.getItem(LANGUAGE_KEY);
		return stored && /^(auto|[a-z]{2}(-[A-Z][a-z]{3})?)$/.test(stored)
			? stored
			: null;
	} catch {
		// Storage can be blocked by the browser.
		return null;
	}
}

/** Keeps the interface language setting for the next start on this device;
    false where the browser blocks storage. */
function keepLanguage(setting: string): boolean {
	try {
		localStorage.setItem(LANGUAGE_KEY, setting);
		return true;
	} catch {
		// The next start shows Automatic's choice first.
		return false;
	}
}

// The interface language this start chose.
let started: Language = "en";

// Every catalog but English, which is in the initial bundle, loads on demand.
const CATALOGS: Record<
	Exclude<Language, "en">,
	() => Promise<{ default: Record<string, string> }>
> = {
	ar: () => import("../locales/ar.json"),
	cs: () => import("../locales/cs.json"),
	de: () => import("../locales/de.json"),
	es: () => import("../locales/es.json"),
	fr: () => import("../locales/fr.json"),
	hi: () => import("../locales/hi.json"),
	id: () => import("../locales/id.json"),
	it: () => import("../locales/it.json"),
	ja: () => import("../locales/ja.json"),
	ko: () => import("../locales/ko.json"),
	nl: () => import("../locales/nl.json"),
	pl: () => import("../locales/pl.json"),
	pt: () => import("../locales/pt.json"),
	ru: () => import("../locales/ru.json"),
	sv: () => import("../locales/sv.json"),
	tr: () => import("../locales/tr.json"),
	vi: () => import("../locales/vi.json"),
	"zh-Hans": () => import("../locales/zh-Hans.json"),
	"zh-Hant": () => import("../locales/zh-Hant.json"),
};

/** Loads the interface language this device last saw, or Automatic's
    choice, and sets the page's `lang` and `dir`: before the first render, so
    that it shows in that language. A catalog that can't load leaves English.
    A Chinese, Japanese or Korean interface loads its fonts at once. */
export async function loadLanguage() {
	const language = interfaceLanguage(
		storedLanguage() ?? "auto",
		navigator.languages,
	);
	started = language;
	if (language !== "en") {
		try {
			setCatalog(language, (await CATALOGS[language]()).default);
		} catch {
			return;
		}
	}
	const root = document.documentElement;
	root.lang = language;
	root.dir = directionOf(language);
	const cjk = cjkOfLanguage(language);
	if (cjk) {
		root.dataset.cjk = cjk;
		loadCjkFonts(cjk);
	}
}

/** Keeps the interface language `setting` on this device and, when it
    changes the language this start chose, reloads the page in it: strings
    aren't rendered again. Compared with that choice rather than with what
    shows, so that a catalog that failed to load doesn't reload again and
    again; and only once kept, since where the browser blocks storage the
    next start would choose the same again. Until then the new language
    shows at the next start. */
export function applyLanguage(setting: string) {
	const kept = keepLanguage(setting);
	if (kept && interfaceLanguage(setting, navigator.languages) !== started) {
		location.reload();
	}
}

// Whether this start saved the language Automatic chose: once per start, so
// that two open devices don't take turns at each settings reload.
let automaticSaved = false;

/** The language Automatic chose on this device, to save once per start as
    the setting `automatic_language` the AI follows, since only a browser
    resolves Automatic: the interface language `shown`. Null while the
    interface language is explicit, when the saved one is already it, once
    this start has saved it, or when English shows only because the catalog
    of the one `chosen` at the start didn't load. */
export function automaticToSave(
	setting: string,
	saved: string | null,
	shown: string,
	chosen: string = started,
): Language | null {
	if (automaticSaved || setting !== "auto" || shown === saved) return null;
	if (shown !== chosen) return null;
	if (!(LANGUAGES as readonly string[]).includes(shown)) return null;
	automaticSaved = true;
	return shown as Language;
}
