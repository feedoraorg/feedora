// SPDX-License-Identifier: AGPL-3.0-only

import { listen } from "../player/player";

/** Starts Listen from the code the app loads first: the player bar shows
    it, and loads the rest of Listen (./controls, ./listen), which reads.
    A silent utterance, spoken within the press, lets the browsers that
    speak only from a user's gesture speak once it has loaded. */

/** A text Listen reads: the element marked `data-listen={key}`, shown as
    `title`, a link to `href`, in the player bar. */
export type ListenTarget = { key: string; title: string; href: string };

/** Whether this browser can read aloud. */
export function canListen(): boolean {
	return typeof speechSynthesis !== "undefined";
}

/** Reads `target` from its start, in place of what plays. */
export function listenTo(target: ListenTarget): void {
	if (!canListen()) return;
	const unlock = new SpeechSynthesisUtterance(" ");
	unlock.volume = 0;
	speechSynthesis.speak(unlock);
	listen(target);
}
