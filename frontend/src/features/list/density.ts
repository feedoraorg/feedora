import { useStoredChoice } from "./filter";

const KEY = "feedora.compact";

function stored(): boolean {
	try {
		return localStorage.getItem(KEY) !== null;
	} catch {
		return false;
	}
}

/** Row density (product §5): Compact sets each list row on one line. Kept
    on this device, as a phone and a desktop often want different ones. */
export function useCompactRows(): [boolean, (compact: boolean) => void] {
	return useStoredChoice(KEY, "1", stored);
}
