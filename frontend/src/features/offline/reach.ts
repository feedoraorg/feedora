// SPDX-License-Identifier: AGPL-3.0-only

// Whether Feedora answers, and what this device keeps in its place. Only where
// there is a library: elsewhere lib/api.ts asks the server alone.

import { useSyncExternalStore } from "react";
import { libraryFacts } from "./device";

// How long the server may stay silent before the kept answer shows. Doubled
// by an answer that comes later: a slow connection isn't a lost one.
let patience = 3000;
const MOST_PATIENCE = 30_000;
// The first screen's requests began with the page, which leaves them less.
const LEAST_PATIENCE = 500;

let isAway = false;
// When the server last answered anything, by performance.now().
let answeredAt = 0;
const listeners = new Set<() => void>();

/** Feedora can't be reached: this device reads what it keeps. Never without a
    library. */
export const isFeedoraAway = () => isAway;

function setAway(away: boolean) {
	if (away === isAway) return;
	isAway = away;
	for (const listener of listeners) listener();
}

/** Feedora answered something. */
export function foundFeedora() {
	answeredAt = performance.now();
	setAway(false);
}

/** A request couldn't reach Feedora. */
export function lostFeedora() {
	if (libraryFacts()) setAway(true);
}

function subscribe(listener: () => void) {
	listeners.add(listener);
	return () => listeners.delete(listener);
}

/** Resolves once Feedora can't be reached. */
export const whenAway = () =>
	new Promise<null>((resolve) => {
		if (isAway) return resolve(null);
		const stop = subscribe(() => {
			stop();
			resolve(null);
		});
	});

export const useIsAway = () => useSyncExternalStore(subscribe, isFeedoraAway);

/** The library's answer to a GET; undefined when it has none. */
export async function keptAnswer(url: string): Promise<unknown> {
	try {
		return await (await import("./answers")).answer(url);
	} catch {
		return undefined;
	}
}

/** The server's answer to a GET, or the library's when the server can't be
    reached or stays silent. What the library doesn't keep fails as `notKept`:
    once the server was silent again, instead of after minutes. */
export async function serverOrKept<T>(
	url: string,
	ask: () => Promise<T>,
	notKept: () => Error & { code: string },
): Promise<T> {
	// The status is how Feedora is found again: the server's alone, with a limit
	// of its own.
	const isStatus = url.startsWith("/api/status");
	const kept = async () =>
		isStatus ? undefined : ((await keptAnswer(url)) as T);
	if (isAway) {
		const answer = await kept();
		if (answer !== undefined) return answer;
	}
	const asked = ask();
	let isLate = false;
	asked.then(
		() => {
			if (isLate) patience = Math.min(2 * patience, MOST_PATIENCE);
		},
		// Handled below, unless it comes once nobody waits for it.
		() => {},
	);
	const answerInTime = () =>
		Promise.race([asked.then((value) => ({ value })), silence()]);
	try {
		const answer = await answerInTime();
		if (answer) return answer.value;
	} catch (error) {
		if ((error as { code?: string }).code !== notKept().code) throw error;
		const answer = await kept();
		if (answer !== undefined) return answer;
		throw notKept();
	}
	isLate = true;
	setAway(true);
	if (isStatus) return asked;
	const answer = await kept();
	if (answer !== undefined) return answer;
	// The status is asked meanwhile (StatusBanners).
	const late = await answerInTime();
	if (late) return late.value;
	throw notKept();
}

/** Resolves once the server answered nothing at all for as long as it may. */
async function silence(): Promise<null> {
	// The first screen's requests began with the page.
	let wait = answeredAt
		? patience
		: Math.max(patience - performance.now(), LEAST_PATIENCE);
	while (true) {
		const since = performance.now();
		await new Promise((resolve) => setTimeout(resolve, wait));
		if (answeredAt <= since) return null;
		wait = patience;
	}
}
