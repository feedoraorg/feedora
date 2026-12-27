// SPDX-License-Identifier: AGPL-3.0-only

import { useCallback, useEffect } from "react";
import { useStoredChoice } from "../features/list/filter";
import { isShortcutPress } from "../lib/keys";
import { useMediaQuery } from "../lib/media";
import { useShortcut } from "../lib/shortcuts";

/** Focus needs the list and reader side by side; a phone shows one pane. */
const SIDE_BY_SIDE = "(width >= 768px)";
const KEY = "feedora.focus";

// The former Single pane layout's choice (product §5, Layout): a device
// that made it reads with Focus on instead.
const SINGLE_PANE_KEY = "feedora.listLayout";

function stored(): boolean {
	try {
		if (localStorage.getItem(SINGLE_PANE_KEY) !== null) {
			localStorage.removeItem(SINGLE_PANE_KEY);
			localStorage.setItem(KEY, "1");
		}
		return localStorage.getItem(KEY) !== null;
	} catch {
		return false;
	}
}

/** Focus (product §5): the open article alone, the sidebar and the list
    hidden. `f` and the toolbar's button toggle it, Escape leaves it, and it
    is remembered on the device. It applies only while an article is open, so
    that the list always shows without one. Null where it doesn't apply. */
export function useFocusMode(isReaderOpen: boolean) {
	const isSideBySide = useMediaQuery(SIDE_BY_SIDE);
	const [isOn, setOn] = useStoredChoice(KEY, "1", stored);
	const applies = isSideBySide && isReaderOpen;
	const toggle = useCallback(() => {
		// Focus in a pane about to hide moves to the button that brings it
		// back.
		if (!isOn && !document.activeElement?.closest("[data-pane=reader]")) {
			document.querySelector<HTMLElement>("[data-focus-mode]")?.focus();
		}
		setOn(!isOn);
	}, [isOn, setOn]);
	useShortcut("focus", applies ? toggle : null);

	const isFocused = applies && isOn;
	useEffect(() => {
		if (!isFocused) return;
		const onKeyDown = (event: KeyboardEvent) => {
			// Dialogs, drawers and menus take their own Escape first.
			if (event.key !== "Escape" || !isShortcutPress(event)) return;
			event.preventDefault();
			setOn(false);
		};
		document.addEventListener("keydown", onKeyDown);
		return () => document.removeEventListener("keydown", onKeyDown);
	}, [isFocused, setOn]);

	return applies ? { isFocused, toggle } : null;
}

export type FocusMode = NonNullable<ReturnType<typeof useFocusMode>>;
