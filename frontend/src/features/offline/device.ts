// SPDX-License-Identifier: AGPL-3.0-only

// What this device knows of offline reading without opening its database: small
// and synchronous, as the app's first code reads it.

import { useMemo, useSyncExternalStore } from "react";
import { IS_DEMO } from "../../lib/demo";

const SWITCH_KEY = "feedora.offline";
const LIBRARY_KEY = "feedora.library";

/** What the library holds, kept beside it (library.ts). */
export type LibraryFacts = {
	/** When its list was read, in milliseconds. */
	at: number;
	articles: number;
	/** The last update stopped because the browser gives no more room. */
	isFull?: boolean;
};

function stored(key: string): string | null {
	try {
		return localStorage.getItem(key);
	} catch {
		// Storage can be blocked by the browser.
		return null;
	}
}

const listeners = new Set<() => void>();

function keep(key: string, value: string | null) {
	try {
		if (value === null) localStorage.removeItem(key);
		else localStorage.setItem(key, value);
	} catch {
		// Blocked storage has no database either.
	}
	for (const listener of listeners) listener();
}

/** Runs `listener` after a change here or in another tab. */
function subscribe(listener: () => void) {
	listeners.add(listener);
	window.addEventListener("storage", listener);
	return () => {
		listeners.delete(listener);
		window.removeEventListener("storage", listener);
	};
}

/** Whether the browser can keep the app and its articles here: over HTTPS, or
    on the machine itself, and not in every private window. */
export function canReadOffline(): boolean {
	return (
		!IS_DEMO &&
		isSecureContext &&
		"serviceWorker" in navigator &&
		"caches" in globalThis &&
		"indexedDB" in globalThis &&
		"locks" in navigator
	);
}

/** Whether offline reading is on for this device. */
export function isOfflineOn(): boolean {
	return stored(SWITCH_KEY) === "on" && canReadOffline();
}

export const useOfflineOn = () => useSyncExternalStore(subscribe, isOfflineOn);

export function switchOffline(isOn: boolean) {
	keep(SWITCH_KEY, isOn ? "on" : "off");
	// Else a browser short of room may clear it all. Asked once: Firefox asks
	// the user.
	if (isOn) navigator.storage?.persist?.().catch(() => {});
}

/** On by default in the installed app, which is opened anywhere. Kept as a
    choice: a tab of the same browser shares its storage. */
export function followInstalled() {
	if (stored(SWITCH_KEY) !== null || !canReadOffline()) return;
	// Not "fullscreen": a tab can be too.
	const modes = ["standalone", "minimal-ui", "window-controls-overlay"];
	const isInstalled =
		modes.some((mode) => matchMedia(`(display-mode: ${mode})`).matches) ||
		// iOS before 17.
		("standalone" in navigator && navigator.standalone === true);
	if (isInstalled) switchOffline(true);
}

/** What is kept to read offline; null before the first update. */
export const libraryFacts = () => factsOf(stored(LIBRARY_KEY));

export function useLibraryFacts(): LibraryFacts | null {
	const text = useSyncExternalStore(subscribe, () => stored(LIBRARY_KEY));
	return useMemo(() => factsOf(text), [text]);
}

function factsOf(text: string | null): LibraryFacts | null {
	try {
		const facts = JSON.parse(text ?? "null");
		return typeof facts?.at === "number" ? facts : null;
	} catch {
		return null;
	}
}

export const setLibraryFacts = (facts: LibraryFacts | null) =>
	keep(LIBRARY_KEY, facts && JSON.stringify(facts));
