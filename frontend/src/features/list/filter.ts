import { useCallback, useSyncExternalStore } from "react";
import { filterKey, type ListView, storedUnread } from "../../app/boot";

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

/** The view's Unread | All choice, remembered on this device, and its setter.
    Starred has no choice. */
export function useUnreadOnly(
	view: ListView,
): [boolean, (unread: boolean) => void] {
	const key = filterKey(view);
	const unread = useSyncExternalStore(subscribe, () => storedUnread(view));
	const setUnread = useCallback(
		(value: boolean) => {
			try {
				if (value) localStorage.removeItem(key);
				else localStorage.setItem(key, "all");
			} catch {
				unstored.set(key, value);
			}
			for (const listener of listeners) listener();
		},
		[key],
	);
	return [unstored.get(key) ?? unread, setUnread];
}
