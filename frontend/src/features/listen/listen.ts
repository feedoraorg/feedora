// SPDX-License-Identifier: AGPL-3.0-only

import { useSyncExternalStore } from "react";
import { t } from "../../lib/i18n";
import { onListenStop, pauseVideos } from "../player/player";
import { onRate, readRate } from "../player/position";
import { follow, onScreen } from "./follow";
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
	/** The voice failed, and it paused there. */
	failed: boolean;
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
// The parts the voice failed on since it last read one, where that began,
// and whether it read any since the last press.
let failures = 0;
let failedAt = 0;
let heard = false;
// A voice may fail on one part, such as an emoji; on this many in a row, it
// doesn't work.
const MAX_FAILURES = 3;
// A paragraph clicked or tapped, read once no second press follows.
let tapped: ReturnType<typeof setTimeout> | undefined;
/** When the paragraph read is scrolled into view (./follow): always, after
    a press; while following, when it reads on by itself, only if the one
    read before is still on screen, so that someone who scrolled away to
    read elsewhere is left there; never, when it is read again. */
type Show = "always" | "following" | "never";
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
	set({ key, index: 0, total: read.length, paused: false, failed: false });
	// After the silent utterance of the press (./start), not cancelling it:
	// some browsers drop what is spoken right after a cancel.
	speak(0, 0, "always", false);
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
	clearTimeout(tapped);
	if (speaking) speaking.onend = speaking.onerror = null;
	speaking = null;
	// Only when needed: some browsers drop what is spoken right after it.
	if (cancel && (speechSynthesis.speaking || speechSynthesis.pending))
		speechSynthesis.cancel();
}

/** Speaks paragraph `index` from its part `from`, showing it as `show`
    says. */
function speak(index: number, from: number, show: Show, cancel = true) {
	if (!state) return;
	const before = elementOf(state.index);
	const shown =
		show === "always" ||
		(show === "following" && before !== undefined && onScreen(before));
	if (show === "always") {
		failures = 0;
		heard = false;
	}
	pauseVideos();
	quiet(cancel);
	const current = generation;
	part = from;
	set({ ...state, index, paused: false, failed: false });
	const element = highlight(index);
	if (shown && element) follow(element);
	const next = (hasFailed: boolean) => {
		if (current !== generation || !state) return;
		if (!hasFailed) heard = true;
		else if (failures === 0) failedAt = index;
		failures = hasFailed ? failures + 1 : 0;
		if (failures === MAX_FAILURES) return giveUp();
		const paragraph = read[index];
		if (paragraph && part + 1 < paragraph.parts.length) {
			part += 1;
			say(paragraph.parts[part] ?? "", next);
		} else if (index + 1 < read.length) speak(index + 1, 0, "following");
		else if (heard) finish();
		else giveUp();
	};
	say(read[index]?.parts[from] ?? "", next);
}

function say(text: string, done: (hasFailed: boolean) => void) {
	const utterance = new SpeechSynthesisUtterance(text);
	if (lang) utterance.lang = lang;
	// The voice chosen in Settings › Audio for the text's language.
	const voice = voiceFor(lang, speechSynthesis.getVoices());
	if (voice) utterance.voice = voice;
	utterance.rate = readRate();
	utterance.onend = () => done(false);
	// A voice that fails on one part goes on with the next.
	utterance.onerror = (event) => {
		if (event.error !== "interrupted" && event.error !== "canceled") done(true);
	};
	speaking = utterance;
	speechSynthesis.speak(utterance);
}

/** Pauses where the voice began to fail, for Play to try again from. */
function giveUp() {
	quiet();
	highlight(failedAt);
	if (state) set({ ...state, index: failedAt, paused: true, failed: true });
}

/** At the end: back to the start, paused. */
function finish() {
	quiet();
	highlight(null);
	if (state) set({ ...state, index: 0, paused: true });
}

/** Plays from the start of the paragraph. */
export function resumeListening() {
	if (state?.paused) speak(state.index, 0, "always");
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
	speak(index, 0, "always");
}

// What a press on the text may not land on to read from there: what a
// press already does something with, and code, which is often selected.
const NOT_TEXT =
	'a, button, input, select, textarea, summary, label, img, video, iframe, pre, code, [role="button"]';

/** The paragraph read that holds `node`, the innermost; -1 for none. The
    text shown again since it started (written again, or re-rendered) is
    taken as it is now, so that what is read is what was pressed. */
function paragraphOf(node: Element): number {
	if (!state) return -1;
	if (read.some(({ element }) => !element.isConnected)) {
		const root = textOf(state.key);
		const now = root ? readable(root, lang || undefined) : [];
		if (now.length === 0) return -1;
		read = now;
		set({
			...state,
			index: Math.min(state.index, read.length - 1),
			total: read.length,
		});
	}
	let index = -1;
	read.forEach(({ element }, at) => {
		const held = read[index]?.element;
		// The first of an element's paragraphs, and the innermost element.
		if (
			element.contains(node) &&
			(!held || (held !== element && held.contains(element)))
		)
			index = at;
	});
	return index;
}

// A click or tap on a paragraph of the text reads from it, playing if
// paused; after DOUBLE_CLICK_GAP, so that a double-click, whose second press
// cancels it, doesn't jump. A press while text is selected only clears the
// selection: by the click, it's gone.
const DOUBLE_CLICK_GAP = 300;
let selected = false;
document.addEventListener("pointerdown", () => {
	clearTimeout(tapped);
	selected = Boolean(getSelection()?.toString());
});
document.addEventListener("click", (event) => {
	const target = event.target;
	if (!state || !(target instanceof Element) || target.closest(NOT_TEXT))
		return;
	if (event.detail > 1 || selected || getSelection()?.toString()) return;
	const index = paragraphOf(target);
	if (index < 0) return;
	clearTimeout(tapped);
	tapped = setTimeout(() => speak(index, 0, "always"), DOUBLE_CLICK_GAP);
});

// A new rate, from the bar, reads the current part again at it, unless
// paused; once the speed slider has stopped for a moment, so that a drag
// doesn't cancel and speak again at each step.
let rated: ReturnType<typeof setTimeout> | undefined;
const RATE_DELAY_MS = 250;
onRate(() => {
	clearTimeout(rated);
	rated = setTimeout(() => {
		if (state && !state.paused) speak(state.index, part, "never");
	}, RATE_DELAY_MS);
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
    text may have been shown again since it started. Returns it. */
function highlight(index: number | null): Element | undefined {
	for (const element of document.querySelectorAll("[data-listening]"))
		element.removeAttribute("data-listening");
	if (index === null) return;
	const element = elementOf(index);
	element?.setAttribute("data-listening", "");
	return element;
}

/** Paragraph `index`'s element on the page as it is now. */
function elementOf(index: number): Element | undefined {
	if (!state) return;
	const element = read[index]?.element;
	if (!element || element.isConnected) return element;
	const root = textOf(state.key);
	return root ? readable(root)[index]?.element : undefined;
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
		speak(state.index, 0, "following");
});

function subscribe(listener: () => void) {
	listeners.add(listener);
	return () => listeners.delete(listener);
}

/** What Listen reads, if anything. */
export function useListening(): Listening | null {
	return useSyncExternalStore(subscribe, () => state);
}
