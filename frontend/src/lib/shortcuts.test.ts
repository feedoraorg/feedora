import { expect, test } from "vitest";
import { hasMessage } from "./i18n";
import {
	keyName,
	SHORTCUTS,
	type ShortcutId,
	shortcutGroups,
	shortcutHint,
	shortcutOf,
} from "./shortcuts";

// A target whose closest() matches only the given selectors' elements.
function target(matches: (selector: string) => boolean = () => false) {
	return { closest: (selector: string) => (matches(selector) ? {} : null) };
}

function press(key: string, init: Partial<KeyboardEvent> = {}) {
	return { key, target: target(), ...init } as unknown as KeyboardEvent;
}

test.each([
	["b", "sidebar"],
	["/", "search"],
	["z", "undo"],
	["?", "help"],
] as const)("%s runs %s", (key, id) => {
	expect(shortcutOf(press(key))).toBe(id);
});

test("the typed character counts, whatever Shift took to type it", () => {
	// On AZERTY `?` and `/` take Shift, on QWERTY `/` doesn't.
	expect(shortcutOf(press("?", { shiftKey: true }))).toBe("help");
	expect(shortcutOf(press("/", { shiftKey: true }))).toBe("search");
	expect(shortcutOf(press("/"))).toBe("search");
});

test("a letter follows Shift, not Caps Lock", () => {
	// Caps Lock on: the letter alone.
	expect(shortcutOf(press("B"))).toBe("sidebar");
	expect(shortcutOf(press("b", { shiftKey: true }))).toBe(null);
	expect(shortcutOf(press("B", { shiftKey: true }))).toBe(null);
});

test("Escape is left to the dialogs and drawers", () => {
	expect(shortcutOf(press("Escape"))).toBe(null);
});

test("presses that aren't shortcuts run nothing", () => {
	expect(shortcutOf(press("b", { ctrlKey: true }))).toBe(null);
	expect(shortcutOf(press("x"))).toBe(null);
	const inField = target(() => true);
	expect(shortcutOf(press("b", { target: inField as never }))).toBe(null);
});

test("each key runs one shortcut and has a label", () => {
	const keys = Object.values(SHORTCUTS).flatMap((s) => s.keys);
	expect(new Set(keys).size).toBe(keys.length);
	for (const shortcut of Object.values(SHORTCUTS)) {
		expect(hasMessage(shortcut.label)).toBe(true);
	}
});

test("keys show as the help writes them", () => {
	expect(keyName("A")).toBe("Shift+A");
	expect(keyName("Escape")).toBe("Esc");
	expect(keyName("Enter")).toBe("Enter");
	expect(keyName("?")).toBe("?");
	expect(shortcutHint("sidebar")).toBe("b");
});

test("the help groups the shortcuts in the table's order", () => {
	const groups = shortcutGroups();
	expect(groups.map(([group]) => group)).toEqual([
		"navigation",
		"article",
		"general",
	]);
	const ids: ShortcutId[] = groups.flatMap(([, ids]) => ids);
	expect(ids).toEqual(Object.keys(SHORTCUTS));
});
