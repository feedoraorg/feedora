import { interfaceLanguage, type Language, setCatalog } from "./i18n";

/** The storage key of this device's copy of the interface language setting. */
export const LANGUAGE_KEY = "feedora.language";

/** The interface language setting this device last saw ("auto" or a code). */
export function storedLanguage(): string | null {
	try {
		const stored = localStorage.getItem(LANGUAGE_KEY);
		return stored && /^(auto|[a-z]{2})$/.test(stored) ? stored : null;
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
const CATALOGS = {
	fr: () => import("../locales/fr.json"),
};

/** Loads the interface language this device last saw, or Automatic's
    choice, and sets the page's `lang`: before the first render, so that it
    shows in that language. A catalog that can't load leaves English. */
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
	document.documentElement.lang = language;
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
