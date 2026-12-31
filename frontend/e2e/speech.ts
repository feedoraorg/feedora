// SPDX-License-Identifier: AGPL-3.0-only

import type { Page } from "@playwright/test";

declare global {
	interface Window {
		spoken: { text: string; lang: string; rate: number; voice?: string }[];
		speaking: boolean;
		/** Ends the utterance being spoken. */
		finish: () => void;
		/** Fails on the utterance being spoken, as a voice that doesn't work. */
		fail: () => void;
		/** Stops all speech, as Chrome on Android does once the app is off
		    screen: the utterance reports "interrupted". */
		stopAll: () => void;
	}
}

/** A voice the stub lists. */
export type StubVoice = { name: string; lang: string };

/** A speechSynthesis that records what it's asked to say and speaks until
    the test calls finish(). It lists `voices`, from the start or, with
    `late`, only after a voiceschanged as Chrome does. */
export async function stubSpeech(
	page: Page,
	{ voices = [], late = false }: { voices?: StubVoice[]; late?: boolean } = {},
) {
	await page.addInitScript(
		({ voices, late }) => {
			type Fake = {
				text: string;
				lang: string;
				rate: number;
				voice: { name: string } | null;
				onend: (() => void) | null;
				onerror: ((event: { error: string }) => void) | null;
			};
			let current: Fake | null = null;
			window.spoken = [];
			window.speaking = false;
			window.finish = () => {
				const done = current;
				current = null;
				window.speaking = false;
				done?.onend?.();
			};
			const failWith = (error: string) => {
				const failed = current;
				current = null;
				window.speaking = false;
				failed?.onerror?.({ error });
			};
			window.fail = () => failWith("voice-unavailable");
			window.stopAll = () => failWith("interrupted");
			class Utterance {
				text: string;
				lang = "";
				rate = 1;
				voice: { name: string } | null = null;
				onend: (() => void) | null = null;
				onerror: ((event: { error: string }) => void) | null = null;
				constructor(text: string) {
					this.text = text;
				}
			}
			Object.defineProperty(window, "SpeechSynthesisUtterance", {
				value: Utterance,
			});
			const listed = voices.map((voice) => ({
				...voice,
				voiceURI: `stub:${voice.name}`,
				default: false,
				localService: true,
			}));
			let shown = late ? [] : listed;
			const events = new EventTarget();
			if (late)
				setTimeout(() => {
					shown = listed;
					events.dispatchEvent(new Event("voiceschanged"));
				}, 300);
			Object.defineProperty(window, "speechSynthesis", {
				value: {
					getVoices: () => shown,
					addEventListener: events.addEventListener.bind(events),
					removeEventListener: events.removeEventListener.bind(events),
					get speaking() {
						return current !== null;
					},
					pending: false,
					speak(utterance: Fake) {
						// The silent one spoken within the press.
						if (utterance.text.trim() === "") return;
						current = utterance;
						window.speaking = true;
						window.spoken.push({
							text: utterance.text,
							lang: utterance.lang,
							rate: utterance.rate,
							voice: utterance.voice?.name,
						});
					},
					// As Safari does: the cancelled one ends at once; others report
					// an error later.
					cancel() {
						const stopped = current;
						current = null;
						window.speaking = false;
						stopped?.onend?.();
						setTimeout(() => stopped?.onerror?.({ error: "interrupted" }));
					},
				},
			});
		},
		{ voices, late },
	);
}

/** What the stub was asked to say, in order. */
export const spoken = (page: Page) =>
	page.evaluate(() => window.spoken.map(({ text }) => text));
