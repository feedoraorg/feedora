import { useEffect } from "react";
import { useStoredChoice } from "../features/list/filter";
import { isShortcutPress } from "../lib/keys";
import { useMediaQuery } from "../lib/media";

/** Split needs the list and reader side by side; a phone shows one pane. */
const SIDE_BY_SIDE = "(width >= 768px)";
const KEY = "feedora.listLayout";

function stored(): boolean {
	try {
		return localStorage.getItem(KEY) !== null;
	} catch {
		return false;
	}
}

/** The layout chosen on this device (product §5): List (true) or Split. */
export function useListLayoutChoice(): [boolean, (list: boolean) => void] {
	return useStoredChoice(KEY, "1", stored);
}

/** Whether List layout applies: chosen, on a screen wide enough for Split.
    A phone shows one pane at a time either way. */
export function useListLayout(): boolean {
	const [isChosen] = useListLayoutChoice();
	return useMediaQuery(SIDE_BY_SIDE) && isChosen;
}

/** Escape runs `close`, unless a dialog, menu or field takes it first. */
export function useEscape(close: (() => void) | null) {
	useEffect(() => {
		if (!close) return;
		const onKeyDown = (event: KeyboardEvent) => {
			if (event.key !== "Escape" || !isShortcutPress(event)) return;
			event.preventDefault();
			close();
		};
		document.addEventListener("keydown", onKeyDown);
		return () => document.removeEventListener("keydown", onKeyDown);
	}, [close]);
}
