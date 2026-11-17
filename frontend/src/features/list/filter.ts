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
// The choices made while the browser blocks storage, until a reload.
const unstored = new Map<string, boolean>();

// Also when another tab changes a choice.
function subscribe(listener: () => void) {
	listeners.add(listener);
	addEventListener("storage", listener);
	return () => {
		listeners.delete(listener);
		removeEventListener("storage", listener);
	};
}

/** A choice remembered on this device under `key`: on while `value` is
    stored, which `read` tells. */
export function useStoredChoice(
	key: string,
	value: string,
	read: () => boolean,
): [boolean, (on: boolean) => void] {
	const on = useSyncExternalStore(subscribe, read);
	const setOn = useCallback(
		(next: boolean) => {
			try {
				if (next) localStorage.setItem(key, value);
				else localStorage.removeItem(key);
			} catch {
				unstored.set(key, next);
			}
			for (const listener of listeners) listener();
		},
		[key, value],
	);
	return [unstored.get(key) ?? on, setOn];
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

/** The view's Top | Latest choice (true for Top) and its setter. Starred
    has no choice. */
export function useTop(view: ListView): [boolean, (top: boolean) => void] {
	const [latest, setLatest] = useStoredChoice(
		sortKey(view),
		"latest",
		() => !storedTop(view),
	);
	return [!latest, useCallback((top) => setLatest(!top), [setLatest])];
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
