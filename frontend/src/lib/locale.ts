// SPDX-License-Identifier: AGPL-3.0-only

import { useSyncExternalStore } from "react";
import { AUTO_LOCALE, type LocaleChoice } from "./i18n";

/** The storage key of this device's copy of the regional and time format. */
export const LOCALE_KEY = "feedora.locale";

const HOUR_CYCLES: readonly string[] = ["auto", "h12", "h23"];

/** The regional and time format this device last saw, if stored and valid. */
export function storedLocale(): LocaleChoice | null {
	try {
		const stored: unknown = JSON.parse(
			localStorage.getItem(LOCALE_KEY) ?? "null",
		);
		if (typeof stored !== "object" || stored === null) return null;
		const { region, hour_cycle } = stored as Record<string, unknown>;
		if (typeof region !== "string" || !/^(auto|[A-Z]{2})$/.test(region))
			return null;
		if (typeof hour_cycle !== "string" || !HOUR_CYCLES.includes(hour_cycle))
			return null;
		return { region, hour_cycle } as LocaleChoice;
	} catch {
		// Storage can be blocked by the browser, or hold something else.
		return null;
	}
}

/** Keeps the regional and time format for the next start on this device. */
function keepLocale(choice: LocaleChoice) {
	try {
		localStorage.setItem(LOCALE_KEY, JSON.stringify(choice));
	} catch {
		// Storage can be blocked: the next start shows Automatic first.
	}
}

// The regional and time format in use: this device's last copy until the
// settings load, Automatic without one.
let current: LocaleChoice = storedLocale() ?? AUTO_LOCALE;
const listeners = new Set<() => void>();

/** Uses `choice` from now on, and keeps it on this device for the next start. */
export function setLocaleChoice(choice: LocaleChoice) {
	if (
		choice.region === current.region &&
		choice.hour_cycle === current.hour_cycle
	) {
		return;
	}
	current = choice;
	keepLocale(choice);
	for (const listener of listeners) listener();
}

function subscribe(listener: () => void) {
	listeners.add(listener);
	return () => listeners.delete(listener);
}

/** The regional and time format in use, rendering again when it changes. */
export function useLocaleChoice(): LocaleChoice {
	return useSyncExternalStore(subscribe, () => current);
}
