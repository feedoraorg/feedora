// SPDX-License-Identifier: AGPL-3.0-only

import { useCallback, useEffect, useSyncExternalStore } from "react";
import {
	APPEARANCE_KEY,
	type Appearance,
	applyAppearance,
	keepAppearance,
	parseAppearance,
	storedAppearanceText,
} from "./boot";

const listeners = new Set<() => void>();
// The appearance chosen while the browser blocks storage, until a reload.
let unstored: Appearance | null = null;
// The last appearance read, while its stored text is the same.
let read: { text: string | null; appearance: Appearance } | null = null;

function current(): Appearance {
	if (unstored) return unstored;
	const text = storedAppearanceText();
	if (read?.text !== text) read = { text, appearance: parseAppearance(text) };
	return read.appearance;
}

// Also when another tab changes it.
function subscribe(listener: () => void) {
	listeners.add(listener);
	addEventListener("storage", listener);
	return () => {
		listeners.delete(listener);
		removeEventListener("storage", listener);
	};
}

/** This device's theme and reader size, and a setter that applies and
    keeps a change at once. */
export function useDeviceAppearance(): [
	Appearance,
	(change: Partial<Appearance>) => void,
] {
	const appearance = useSyncExternalStore(subscribe, current);
	const change = useCallback((change: Partial<Appearance>) => {
		const next = { ...current(), ...change };
		unstored = keepAppearance(next) ? null : next;
		for (const listener of listeners) listener();
	}, []);
	return [appearance, change];
}

/** Applies the appearance another tab of this device chose. */
export function useAppearanceOfOtherTabs() {
	useEffect(() => {
		const onStorage = (event: StorageEvent) => {
			// A null key: that tab cleared the whole storage.
			if (event.key === APPEARANCE_KEY || event.key === null)
				applyAppearance(current());
		};
		addEventListener("storage", onStorage);
		return () => removeEventListener("storage", onStorage);
	}, []);
}
