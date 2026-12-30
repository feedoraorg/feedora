// SPDX-License-Identifier: AGPL-3.0-only

import { useCallback, useSyncExternalStore } from "react";
import {
	filterKey,
	type ListChoice,
	type ListView,
	orderKey,
	sortKey,
	storedOldest,
	storedTop,
	storedUnread,
} from "../../app/boot";

const listeners = new Set<() => void>();
// The choices made while the browser blocks storage or has no room left in it,
// until a reload.
const unstored = new Map<string, string | null>();

// Also when another tab changes a choice.
function subscribe(listener: () => void) {
	listeners.add(listener);
	addEventListener("storage", listener);
	return () => {
		listeners.delete(listener);
		removeEventListener("storage", listener);
	};
}

/** A value remembered on this device under `key`, as `read` tells it, or
    null once removed. */
export function useStoredValue(
	key: string,
	read: () => string | null,
): [string | null, (next: string | null) => void] {
	const value = useSyncExternalStore(subscribe, () => {
		const kept = unstored.get(key);
		return kept === undefined ? read() : kept;
	});
	const set = useCallback(
		(next: string | null) => {
			try {
				if (next === null) localStorage.removeItem(key);
				else localStorage.setItem(key, next);
				unstored.delete(key);
			} catch {
				unstored.set(key, next);
			}
			for (const listener of listeners) listener();
		},
		[key],
	);
	return [value, set];
}

function isStored(key: string): boolean {
	try {
		return localStorage.getItem(key) !== null;
	} catch {
		// Storage can be blocked by the browser.
		return false;
	}
}

/** A choice remembered on this device under `key`: `value` is stored while it
    is on, which `read` may tell another way. */
export function useStoredChoice(
	key: string,
	value: string,
	read = () => isStored(key),
): [boolean, (on: boolean) => void] {
	const [stored, set] = useStoredValue(key, () => (read() ? value : null));
	return [
		stored === value,
		useCallback((on: boolean) => set(on ? value : null), [set, value]),
	];
}

/** The view's Unread | All choice and its setter. Starred has no choice. */
export function useUnreadOnly(
	view: ListView,
): [boolean, (unread: boolean) => void] {
	const [all, setAll] = useStoredChoice(
		filterKey(view),
		"all",
		() => !storedUnread(view),
	);
	return [!all, useCallback((unread) => setAll(!unread), [setAll])];
}

/** The view's Top | Latest choice (true for Top) and its setter; Latest by
    default. Starred has no choice. */
export function useTop(view: ListView): [boolean, (top: boolean) => void] {
	return useStoredChoice(sortKey(view), "top", () => storedTop(view));
}

/** The view's Newest first | Oldest first choice and its setter, for
    Latest. Starred has no choice. */
export function useOldestFirst(
	view: ListView,
): [boolean, (oldest: boolean) => void] {
	return useStoredChoice(orderKey(view), "oldest", () => storedOldest(view));
}

/** The choices of the view's list. */
export function useListChoice(view: ListView): ListChoice {
	const [unread] = useUnreadOnly(view);
	const [top] = useTop(view);
	const [oldest] = useOldestFirst(view);
	return { unread, top, oldest };
}
