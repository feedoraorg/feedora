import { useEffect, useRef } from "react";
import { type MessageKey, t } from "./i18n";
import { isShortcutPress } from "./keys";

export type ShortcutGroup = "navigation" | "article" | "general";

type Shortcut = {
	group: ShortcutGroup;
	/** What it does, in the help dialog and tooltips. */
	label: MessageKey;
	/** The typed characters (`KeyboardEvent.key`), so that `?` or `+` work
	    on any layout. A capital letter is Shift and that letter. */
	keys: readonly string[];
	/** Handled by the control itself, such as Escape by dialogs: only listed
	    in the help. */
	isNative?: true;
};

/** Every keyboard shortcut, in the help dialog's order. The handlers come
    from `useShortcut()`, so a key only works where its action exists. */
export const SHORTCUTS = {
	sidebar: { group: "navigation", label: "shortcuts.sidebar", keys: ["b"] },
	search: { group: "navigation", label: "shortcuts.search", keys: ["/"] },
	close: {
		group: "navigation",
		label: "shortcuts.close",
		keys: ["Escape"],
		isNative: true,
	},
	undo: { group: "article", label: "shortcuts.undo", keys: ["z"] },
	help: { group: "general", label: "shortcuts.help", keys: ["?"] },
} as const satisfies Record<string, Shortcut>;

export type ShortcutId = keyof typeof SHORTCUTS;

const IDS = Object.keys(SHORTCUTS) as ShortcutId[];

/** The key as the table spells it: a letter follows Shift, not Caps Lock. */
function typedKey({ key, shiftKey }: KeyboardEvent): string {
	if (!/^[a-z]$/i.test(key)) return key;
	return shiftKey ? key.toUpperCase() : key.toLowerCase();
}

/** The shortcut a key press runs, if any. */
export function shortcutOf(event: KeyboardEvent): ShortcutId | null {
	if (!isShortcutPress(event)) return null;
	const key = typedKey(event);
	return (
		IDS.find((id) => {
			const shortcut: Shortcut = SHORTCUTS[id];
			return !shortcut.isNative && shortcut.keys.includes(key);
		}) ?? null
	);
}

/** How a key shows in the help and tooltips: `Shift+A`, `Esc`. */
export function keyName(key: string): string {
	if (key === "Escape") return t("keys.escape");
	if (/^[A-Z]$/.test(key)) return t("keys.shift", { key });
	return key;
}

/** The shortcut's first key, for a tooltip such as "Star · s". */
export function shortcutHint(id: ShortcutId): string {
	return keyName(SHORTCUTS[id].keys[0]);
}

/** The shortcuts of each group, in order. */
export function shortcutGroups(): [ShortcutGroup, ShortcutId[]][] {
	const groups = new Map<ShortcutGroup, ShortcutId[]>();
	for (const id of IDS) {
		const { group } = SHORTCUTS[id];
		groups.set(group, [...(groups.get(group) ?? []), id]);
	}
	return [...groups];
}

/** Runs `run` on the shortcut's keys while it is not null. A `run` that
    returns false leaves the key press to others. */
export function useShortcut(id: ShortcutId, run: (() => unknown) | null) {
	const latest = useRef(run);
	useEffect(() => {
		latest.current = run;
	});
	const isOn = run !== null;
	useEffect(() => {
		if (!isOn) return;
		const onKeyDown = (event: KeyboardEvent) => {
			if (shortcutOf(event) !== id) return;
			if (latest.current?.() !== false) event.preventDefault();
		};
		document.addEventListener("keydown", onKeyDown);
		return () => document.removeEventListener("keydown", onKeyDown);
	}, [id, isOn]);
}
