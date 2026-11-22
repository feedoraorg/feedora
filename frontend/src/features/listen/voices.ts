import { useSyncExternalStore } from "react";
import { LANGUAGES } from "../../lib/i18n";

/** Device voices (architecture §6, §12): the voice Listen reads each
    language with, and its rate, kept in this browser only. A language is
    the first part of a tag: "fr" for fr-FR and fr-CA. Without a choice, the
    browser picks its own voice for the text's language. */

const VOICES_KEY = "feedora.listen.voices";
const RATE_KEY = "feedora.listen.rate";
export const RATE_MIN = 0.8;
export const RATE_MAX = 2;

/** The part of a browser voice this module reads. */
export type Voice = { voiceURI: string; name: string; lang: string };

/** The language a voice, or a text in `tag`, belongs to. */
export function languageOf(tag: string): string {
	return tag.split(/[-_]/)[0]?.toLowerCase() ?? "";
}

/** The languages the app offers voices for (product §8): the interface
    catalogs' languages, so a new catalog adds its own, then the AI output
    language `output` when it is another. */
export function appLanguages(output: string | undefined): string[] {
	const languages: string[] = [...LANGUAGES];
	const extra = output === undefined ? "" : languageOf(output);
	if (extra && !languages.includes(extra)) languages.push(extra);
	return languages;
}

/** `voices` by language, each language's sorted by name; with `only`, the
    voices of those languages alone. */
export function byLanguage<V extends Voice>(
	voices: readonly V[],
	only?: readonly string[],
): Map<string, V[]> {
	const found = new Map<string, V[]>();
	for (const voice of voices) {
		const language = languageOf(voice.lang);
		if (!language || (only && !only.includes(language))) continue;
		found.set(language, [...(found.get(language) ?? []), voice]);
	}
	for (const list of found.values())
		list.sort((a, b) => a.name.localeCompare(b.name));
	return found;
}

/** The chosen voices, by language, as stored: anything else is no choice. */
export function parseVoices(raw: string | null): Record<string, string> {
	try {
		const parsed: unknown = JSON.parse(raw ?? "{}");
		if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed))
			return {};
		return Object.fromEntries(
			Object.entries(parsed).filter(
				(entry): entry is [string, string] => typeof entry[1] === "string",
			),
		);
	} catch {
		return {};
	}
}

export function readVoices(): Record<string, string> {
	try {
		return parseVoices(localStorage.getItem(VOICES_KEY));
	} catch {
		return {};
	}
}

/** Keeps `voiceURI` for `language`, or the browser's own voice for null. */
export function chooseVoice(
	language: string,
	voiceURI: string | null,
): Record<string, string> {
	const { [language]: _, ...others } = readVoices();
	const chosen =
		voiceURI === null ? others : { ...others, [language]: voiceURI };
	try {
		localStorage.setItem(VOICES_KEY, JSON.stringify(chosen));
	} catch {}
	return chosen;
}

/** The voice chosen for a text in `tag`, if it is still among `voices`. */
export function voiceFor<V extends Voice>(
	tag: string,
	voices: readonly V[],
	chosen: Record<string, string> = readVoices(),
): V | undefined {
	const uri = chosen[languageOf(tag)];
	return uri === undefined
		? undefined
		: voices.find((voice) => voice.voiceURI === uri);
}

/** The rate as stored: 1 unless it is within RATE_MIN and RATE_MAX. */
export function parseRate(raw: string | null): number {
	const rate = Number(raw);
	return raw !== null && rate >= RATE_MIN && rate <= RATE_MAX ? rate : 1;
}

export function readListenRate(): number {
	try {
		return parseRate(localStorage.getItem(RATE_KEY));
	} catch {
		return 1;
	}
}

const rateListeners = new Set<() => void>();

/** Keeps `rate` on this device; Listen, the player bar and Settings follow. */
export function storeListenRate(rate: number): void {
	try {
		localStorage.setItem(RATE_KEY, String(rate));
	} catch {}
	for (const listener of rateListeners) listener();
}

/** Calls `listener` on each change of the rate; returns how to stop. */
export function onListenRate(listener: () => void): () => void {
	rateListeners.add(listener);
	return () => rateListeners.delete(listener);
}

/** The rate, kept up to date. */
export function useListenRate(): number {
	return useSyncExternalStore(onListenRate, readListenRate);
}

/** What a preview says, in `language` itself: its name and today's date,
    such as "français. vendredi 20 novembre 2026." */
export function previewText(language: string, now = new Date()): string {
	try {
		const name = new Intl.DisplayNames([language], { type: "language" }).of(
			language,
		);
		const date = new Intl.DateTimeFormat(language, {
			dateStyle: "full",
		}).format(now);
		return `${name ?? language}. ${date}.`;
	} catch {
		return language;
	}
}

/** Says the preview of `language` with `voice`, or the browser's own, at
    `rate`, cutting short what the voice says. */
// Held while it speaks: Chrome may collect an utterance nothing refers to.
let previewing: SpeechSynthesisUtterance | null = null;

export function preview(
	language: string,
	voice: SpeechSynthesisVoice | undefined,
	rate: number,
): void {
	if (speechSynthesis.speaking || speechSynthesis.pending)
		speechSynthesis.cancel();
	const utterance = new SpeechSynthesisUtterance(previewText(language));
	utterance.lang = voice?.lang ?? language;
	if (voice) utterance.voice = voice;
	utterance.rate = rate;
	utterance.onend = utterance.onerror = () => {
		if (previewing === utterance) previewing = null;
	};
	previewing = utterance;
	speechSynthesis.speak(utterance);
}

// Some browsers list their voices only later, with voiceschanged.
let voices: readonly SpeechSynthesisVoice[] | null = null;

function subscribe(listener: () => void) {
	const changed = () => {
		voices = speechSynthesis.getVoices();
		listener();
	};
	speechSynthesis.addEventListener("voiceschanged", changed);
	// Listed, or changed, between the last look and now.
	const now = speechSynthesis.getVoices();
	const before = snapshot();
	if (
		now.length !== before.length ||
		now.some((voice, i) => voice !== before[i])
	)
		changed();
	return () => speechSynthesis.removeEventListener("voiceschanged", changed);
}

function snapshot(): readonly SpeechSynthesisVoice[] {
	voices ??= speechSynthesis.getVoices();
	return voices;
}

/** The browser's voices, kept up to date; where `speechSynthesis` exists. */
export function useVoices(): readonly SpeechSynthesisVoice[] {
	return useSyncExternalStore(subscribe, snapshot);
}
