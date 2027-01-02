// SPDX-License-Identifier: AGPL-3.0-only

// What this device knows of offline reading without opening its database: small
// and synchronous, as the app's first code reads it.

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

/** Whether the browser can keep the app and its articles here: over HTTPS, or
    on the machine itself. */
export function canReadOffline(): boolean {
	return (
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

/** What is kept to read offline; null before the first update. */
export function libraryFacts(): LibraryFacts | null {
	try {
		const facts = JSON.parse(stored(LIBRARY_KEY) ?? "null");
		return typeof facts?.at === "number" ? facts : null;
	} catch {
		return null;
	}
}

export function setLibraryFacts(facts: LibraryFacts | null) {
	try {
		if (facts) localStorage.setItem(LIBRARY_KEY, JSON.stringify(facts));
		else localStorage.removeItem(LIBRARY_KEY);
	} catch {
		// Blocked storage has no database either.
	}
}
