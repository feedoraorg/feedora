// SPDX-License-Identifier: AGPL-3.0-only

import { createContext, useContext, useEffect, useRef } from "react";
import { type MessageKey, t } from "./i18n";
import { isShortcutPress } from "./keys";

export type ShortcutGroup = "navigation" | "article" | "ai" | "general";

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
	next: { group: "navigation", label: "shortcuts.next", keys: ["j"] },
	previous: { group: "navigation", label: "shortcuts.previous", keys: ["k"] },
	open: { group: "navigation", label: "shortcuts.open", keys: ["o", "Enter"] },
	original: { group: "navigation", label: "shortcuts.original", keys: ["v"] },
	sidebar: { group: "navigation", label: "shortcuts.sidebar", keys: ["b"] },
	search: { group: "navigation", label: "shortcuts.search", keys: ["/"] },
	focus: { group: "navigation", label: "shortcuts.focus", keys: ["f"] },
	refreshAll: {
		group: "navigation",
		label: "shortcuts.refreshAll",
		keys: ["R"],
	},
	close: {
		group: "navigation",
		label: "shortcuts.close",
		keys: ["Escape"],
		isNative: true,
	},
	toggleRead: { group: "article", label: "shortcuts.toggleRead", keys: ["m"] },
	star: { group: "article", label: "shortcuts.star", keys: ["s"] },
	pick: { group: "article", label: "shortcuts.pick", keys: ["p"] },
	highlight: {
		group: "article",
		label: "shortcuts.highlight",
		keys: ["h"],
	},
	tick: { group: "article", label: "shortcuts.tick", keys: ["x"] },
	like: { group: "article", label: "shortcuts.like", keys: ["+"] },
	dislike: { group: "article", label: "shortcuts.dislike", keys: ["-"] },
	markAllRead: {
		group: "article",
		label: "shortcuts.markAllRead",
		keys: ["A"],
	},
	undo: { group: "article", label: "shortcuts.undo", keys: ["z"] },
	summarize: {
		group: "ai",
		label: "shortcuts.summarize",
		keys: ["S"],
	},
	chat: { group: "ai", label: "shortcuts.chat", keys: ["c"] },
	listen: { group: "ai", label: "shortcuts.listen", keys: ["l"] },
	why: { group: "ai", label: "shortcuts.why", keys: ["y"] },
	help: { group: "general", label: "shortcuts.help", keys: ["?"] },
} as const satisfies Record<string, Shortcut>;

export type ShortcutId = keyof typeof SHORTCUTS;

const OFF_KEY = "feedora.shortcuts";
// What was chosen when the browser blocks storage.
let isOn = true;

/** Whether the single-key shortcuts run on this device: a person who
    dictates or presses keys by accident can turn them off (WCAG 2.1.4). */
export function areShortcutsOn(): boolean {
	try {
		return localStorage.getItem(OFF_KEY) !== "off";
	} catch {
		return isOn;
	}
}

export function setShortcutsOn(on: boolean): void {
	isOn = on;
	try {
		if (on) localStorage.removeItem(OFF_KEY);
		else localStorage.setItem(OFF_KEY, "off");
	} catch {
		// Kept until the page closes.
	}
}

const IDS = Object.keys(SHORTCUTS) as ShortcutId[];

// What a keyboard of another alphabet types, such as Cyrillic or Arabic, or
// "Process", a key an input method takes.
const OTHER_ALPHABET =
	/^(?![\p{sc=Latin}\p{sc=Common}])[\p{L}\p{M}]|^(؟|Process)$/u;

/** The key as the table spells it: a letter follows Shift, not Caps Lock. On
    a keyboard of another alphabet, it is the one at its place on a US one. */
function typedKey({ key, code, shiftKey }: KeyboardEvent): string {
	if (OTHER_ALPHABET.test(key))
		key =
			{ Slash: "/?", Equal: "=+", Minus: "-_" }[code]?.[+shiftKey] ??
			code.replace("Key", "");
	if (!/^[a-z]$/i.test(key)) return key;
	return shiftKey ? key.toUpperCase() : key.toLowerCase();
}

/** The shortcut a key press runs, if any: Enter alone once they are turned
    off. Enter on a link or button is that control's own. */
export function shortcutOf(event: KeyboardEvent): ShortcutId | null {
	if (!isShortcutPress(event)) return null;
	const key = typedKey(event);
	if (key === "Enter") {
		const target = event.target as Partial<Element> | null;
		if (target?.closest?.("a, button, [role], [tabindex]")) return null;
	} else if (!areShortcutsOn()) return null;
	return (
		IDS.find((id) => {
			const shortcut: Shortcut = SHORTCUTS[id];
			return !shortcut.isNative && shortcut.keys.includes(key);
		}) ?? null
	);
}

/** How a key shows in the help and tooltips: `Shift+A`, `Esc`, `Enter`. */
export function keyName(key: string): string {
	if (key === "Escape") return t("keys.escape");
	if (key === "Enter") return t("keys.enter");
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

/** True around what still shows but no longer answers keys, such as the
    article in a reader sliding shut (app/readerPhase.ts). */
export const ShortcutsOff = createContext(false);

/** Runs `run` on the shortcut's keys while it is not null. A `run` that
    returns false leaves the key press to others. */
export function useShortcut(id: ShortcutId, run: (() => unknown) | null) {
	const latest = useRef(run);
	useEffect(() => {
		latest.current = run;
	});
	const isOff = useContext(ShortcutsOff);
	const isOn = run !== null && !isOff;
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

/** Escape runs `close`, unless a dialog, menu or field takes it first. */
export function useEscape(close: (() => void) | null) {
	const isOff = useContext(ShortcutsOff);
	useEffect(() => {
		if (!close || isOff) return;
		const onKeyDown = (event: KeyboardEvent) => {
			if (event.key !== "Escape" || !isShortcutPress(event)) return;
			event.preventDefault();
			close();
		};
		document.addEventListener("keydown", onKeyDown);
		return () => document.removeEventListener("keydown", onKeyDown);
	}, [close, isOff]);
}
