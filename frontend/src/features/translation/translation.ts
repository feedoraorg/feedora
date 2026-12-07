import type { ArticleTranslation, Item } from "../../lib/apiTypes";
import { useStoredChoice } from "../list/filter";

/** A run of a translation as the server stored it (`part` events). */
export type Part = { index: number; text: string; title?: string };

/** The language a tag names, without its script or region: `fr-CA` is
    French. */
export function primary(tag: string): string {
	return tag.split("-")[0]?.toLowerCase() ?? "";
}

/** The languages written right to left, by their primary tag. */
const RIGHT_TO_LEFT = new Set(["ar", "fa", "he", "ps", "sd", "ug", "ur", "yi"]);

/** The direction a translation into `tag` is written in. Set on the text as
    it shows, not left to `dir="auto"`: a browser may not look again when
    the text in place changes to another script (product §6). */
export function writingDirection(tag: string): "rtl" | "ltr" {
	return RIGHT_TO_LEFT.has(primary(tag)) ? "rtl" : "ltr";
}

/** Whether Translate to the AI output language `target` is offered: the
    article is in another language, or says none (product §6). */
export function offersTranslation(item: Item, target: string): boolean {
	return !item.lang || primary(item.lang) !== primary(target);
}

/** Translate to…'s first choice: the language picked last on this device,
    else `preset` (the AI output language, null until settings load), the first that isn't the
    article's own declared language `own`; none when both are (product §6). */
export function firstChoice(
	picked: string | null,
	preset: string | null,
	own: string | null,
): string | null {
	return [picked, preset].find((tag) => tag && !isOwn(tag, own)) ?? null;
}

/** Whether `tag` is the article's own declared language `own`. */
export function isOwn(tag: string, own: string | null): boolean {
	return own !== null && primary(tag) === primary(own);
}

/** The translation shown: the one in `chosen`, else the newest; none when
    the original is chosen (`null`). */
export function shownTranslation(
	translations: ArticleTranslation[],
	chosen: string | null | undefined,
): ArticleTranslation | null {
	if (chosen === null) return null;
	return (
		translations.find((each) => each.lang === chosen) ?? translations[0] ?? null
	);
}

/** The text of a translation being written: the runs stored, then the batch
    being written, its title line left out while the first batch writes it.
    The runs join by line breaks, as the server joins them. */
export function writtenSoFar(parts: Part[], writing: string): string {
	const text = parts.length > 0 ? writing : writing.replace(/^# [^\n]*\n?/, "");
	return [...parts.map((part) => part.text), text].join("\n").trim();
}

const PICKED_KEY = "feedora.translateTo";

/** The language last picked in Translate to…, on this device. */
export function pickedLanguage(): string | null {
	try {
		return localStorage.getItem(PICKED_KEY);
	} catch {
		return null;
	}
}

export function rememberLanguage(tag: string): void {
	try {
		localStorage.setItem(PICKED_KEY, tag);
	} catch {
		// Not remembered, as in a private window.
	}
}

/** `parts` with `part` in its place by index: a run written again (the
    server's, after the device's) replaces the one shown. */
export function withPart(parts: Part[], part: Part): Part[] {
	return [...parts.filter((each) => each.index !== part.index), part].sort(
		(a, b) => a.index - b.index,
	);
}

/** Whether this browser has a built-in translator (the Translator API),
    whatever the platform. */
export function hasDeviceTranslator(): boolean {
	return "Translator" in self;
}

const ON_DEVICE_KEY = "feedora.translateOnDevice";

/** Translate on this device: off unless chosen, on this device. */
export function useDeviceTranslation() {
	return useStoredChoice(ON_DEVICE_KEY, "1", () => {
		try {
			return localStorage.getItem(ON_DEVICE_KEY) !== null;
		} catch {
			return false;
		}
	});
}
