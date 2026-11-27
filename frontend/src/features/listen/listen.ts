import { useSyncExternalStore } from "react";
import { t } from "../../lib/i18n";
import { onListenStop, pauseVideos } from "../player/player";
import { onRate, readRate } from "../player/position";
import { type Paragraph, paragraphs } from "./paragraphs";
import { voiceFor } from "./voices";

/** Listen (architecture §12): the device's voice reads a rendered text, one
    utterance per paragraph part, highlighting the paragraph it reads.
    Nothing reaches the server; only the voices (./voices) and the
    player's speed are kept. The text is the element marked `data-listen={key}`; the
    player bar (./controls) starts it and shows what reads. Pausing cancels, and play starts the
    paragraph again: pause() and resume() don't work on every phone. */

export type Listening = {
	key: string;
	index: number;
	total: number;
	paused: boolean;
};

let state: Listening | null = null;
let read: Paragraph<Element>[] = [];
let part = 0;
let lang = "";
// Held while it speaks: Chrome may collect an utterance nothing refers to,
// and its end never comes.
let speaking: SpeechSynthesisUtterance | null = null;
// Bumped on every start, pause and stop, so that the events of an utterance
// cancelled before, which some browsers fire at once and others later, are
// ignored.
let generation = 0;
// A paragraph chosen on the slider, read once it stops moving.
let seeking: ReturnType<typeof setTimeout> | undefined;
const SEEK_DELAY_MS = 250;
const listeners = new Set<() => void>();

function set(next: Listening | null) {
	state = next;
	for (const listener of listeners) listener();
}

/** The text Listen reads for `key`, once it's rendered. */
function textOf(key: string): HTMLElement | null {
	return document.querySelector(`[data-listen="${CSS.escape(key)}"]`);
}

/** Reads the text marked `key` from its start; false when it isn't on the
    page (yet). */
export function startListening(key: string): boolean {
	const root = textOf(key);
	if (!root) return false;
	const language = root.closest("[lang]")?.getAttribute("lang") ?? "";
	const found = readable(root, language || undefined);
	if (found.length === 0) return false;
	read = found;
	lang = language;
	set({ key, index: 0, total: read.length, paused: false });
	// After the silent utterance of the press (./start), not cancelling it:
	// some browsers drop what is spoken right after a cancel.
	speak(0, 0, false);
	return true;
}

/** What Listen reads of `root`: the title it names in
    `data-listen-title` (an element's id), if any, then its paragraphs. */
function readable(root: Element, language?: string): Paragraph<Element>[] {
	const id = root.getAttribute("data-listen-title");
	const title = id ? document.getElementById(id) : null;
	return [
		...(title ? paragraphs<Element>(title, notes(), language) : []),
		...paragraphs<Element>(root, notes(), language),
	];
}

function notes() {
	return {
		code: t("listen.code"),
		table: t("listen.table"),
		caption: t("listen.caption"),
	};
}

/** Ignores the events of what the voice says from now on, and cancels it
    unless `cancel` is false. */
function quiet(cancel = true) {
	generation += 1;
	clearTimeout(seeking);
	if (speaking) speaking.onend = speaking.onerror = null;
	speaking = null;
	// Only when needed: some browsers drop what is spoken right after it.
	if (cancel && (speechSynthesis.speaking || speechSynthesis.pending))
		speechSynthesis.cancel();
}

/** Speaks paragraph `index` from its part `from`. */
function speak(index: number, from: number, cancel = true) {
	if (!state) return;
	pauseVideos();
	quiet(cancel);
	const current = generation;
	part = from;
	set({ ...state, index, paused: false });
	highlight(index);
	const next = () => {
		if (current !== generation || !state) return;
		const paragraph = read[index];
		if (paragraph && part + 1 < paragraph.parts.length) {
			part += 1;
			say(paragraph.parts[part] ?? "", next);
		} else if (index + 1 < read.length) speak(index + 1, 0);
		else finish();
	};
	say(read[index]?.parts[from] ?? "", next);
}

function say(text: string, done: () => void) {
	const utterance = new SpeechSynthesisUtterance(text);
	if (lang) utterance.lang = lang;
	// The voice chosen in Settings › Audio for the text's language.
	const voice = voiceFor(lang, speechSynthesis.getVoices());
	if (voice) utterance.voice = voice;
	utterance.rate = readRate();
	utterance.onend = done;
	// A voice that fails on one part goes on with the next.
	utterance.onerror = (event) => {
		if (event.error !== "interrupted" && event.error !== "canceled") done();
	};
	speaking = utterance;
	speechSynthesis.speak(utterance);
}

/** At the end: back to the start, paused. */
function finish() {
	quiet();
	highlight(null);
	if (state) set({ ...state, index: 0, paused: true });
}

/** Plays from the start of the paragraph. */
export function resumeListening() {
	if (state?.paused) speak(state.index, 0);
}

export function pauseListening() {
	if (!state || state.paused) return;
	quiet();
	set({ ...state, paused: true });
}

/** Goes `by` paragraphs on, or back, and reads from there. */
export function stepListening(by: number) {
	if (!state) return;
	const index = Math.min(Math.max(state.index + by, 0), read.length - 1);
	speak(index, 0);
}

/** Goes to paragraph `index`, as the bar's slider moves: highlighted at
    once, read once the slider has stopped for a moment, so a drag doesn't
    start an utterance at each step. Paused, it stays paused there, and
    play reads from it. */
export function seekListening(index: number) {
	if (!state) return;
	const to = Math.min(Math.max(index, 0), read.length - 1);
	const reading = !state.paused;
	quiet();
	part = 0;
	set({ ...state, index: to });
	highlight(to);
	if (reading) seeking = setTimeout(() => speak(to, 0), SEEK_DELAY_MS);
}

// A new rate, from the bar, reads the current part again at it,
// unless paused.
onRate(() => {
	if (state && !state.paused) speak(state.index, part);
});

/** Stops reading: when something else starts or the bar closes. */
function stopListening() {
	quiet();
	highlight(null);
	read = [];
	set(null);
}
onListenStop(stopListening, pauseListening);

/** Marks paragraph `index` as the one read, on the page as it is now: the
    text may have been shown again since it started. */
function highlight(index: number | null) {
	for (const element of document.querySelectorAll("[data-listening]"))
		element.removeAttribute("data-listening");
	if (index === null || !state) return;
	let element: Element | undefined = read[index]?.element;
	if (element && !element.isConnected) {
		const root = textOf(state.key);
		element = root ? readable(root)[index]?.element : undefined;
	}
	element?.setAttribute("data-listening", "");
}

// Some browsers go on speaking after the page has gone.
addEventListener("pagehide", pauseListening);

// Chrome on Android stops every voice once the app isn't on screen, and
// Safari on iOS alike, ending the utterance as "interrupted": back on
// screen, the paragraph it was reading is read again from its start.
document.addEventListener("visibilitychange", () => {
	if (
		document.visibilityState === "visible" &&
		state &&
		!state.paused &&
		!speechSynthesis.speaking &&
		!speechSynthesis.pending
	)
		speak(state.index, 0);
});

function subscribe(listener: () => void) {
	listeners.add(listener);
	return () => listeners.delete(listener);
}

/** What Listen reads, if anything. */
export function useListening(): Listening | null {
	return useSyncExternalStore(subscribe, () => state);
}
