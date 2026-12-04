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
	["j", "next"],
	["k", "previous"],
	["o", "open"],
	["Enter", "open"],
	["v", "original"],
	["b", "sidebar"],
	["/", "search"],
	["m", "toggleRead"],
	["s", "star"],
	["+", "like"],
	["-", "dislike"],
	["z", "undo"],
	["?", "help"],
] as const)("%s runs %s", (key, id) => {
	expect(shortcutOf(press(key))).toBe(id);
});

test("the typed character counts, whatever Shift took to type it", () => {
	// On AZERTY, `?` and `/` take Shift, `+` doesn't; on QWERTY `+` does.
	expect(shortcutOf(press("?", { shiftKey: true }))).toBe("help");
	expect(shortcutOf(press("/", { shiftKey: true }))).toBe("search");
	expect(shortcutOf(press("+", { shiftKey: true }))).toBe("like");
});

test("a capital letter is Shift and the letter, not Caps Lock", () => {
	expect(shortcutOf(press("A", { shiftKey: true }))).toBe("markAllRead");
	expect(shortcutOf(press("R", { shiftKey: true }))).toBe("refreshAll");
	// Caps Lock on: the letter alone.
	expect(shortcutOf(press("A"))).toBe(null);
	expect(shortcutOf(press("J"))).toBe("next");
	// Shift with Caps Lock still types a lower-case letter.
	expect(shortcutOf(press("a", { shiftKey: true }))).toBe("markAllRead");
	expect(shortcutOf(press("j", { shiftKey: true }))).toBe(null);
});

test("Escape is left to the dialogs and drawers", () => {
	expect(shortcutOf(press("Escape"))).toBe(null);
});

test("Enter on a link or button is the control's own", () => {
	const onControl = target((selector) => selector.includes("button"));
	expect(shortcutOf(press("Enter", { target: onControl as never }))).toBe(null);
	// Other keys there are shortcuts.
	expect(shortcutOf(press("j", { target: onControl as never }))).toBe("next");
});

test("presses that aren't shortcuts run nothing", () => {
	expect(shortcutOf(press("j", { ctrlKey: true }))).toBe(null);
	expect(shortcutOf(press("q"))).toBe(null);
	const inField = target(() => true);
	expect(shortcutOf(press("j", { target: inField as never }))).toBe(null);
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
	expect(SHORTCUTS.open.keys.map(keyName)).toEqual(["o", "Enter"]);
	expect(keyName("?")).toBe("?");
	expect(shortcutHint("star")).toBe("s");
	expect(shortcutHint("markAllRead")).toBe("Shift+A");
});

test("the help groups the shortcuts in the table's order", () => {
	const groups = shortcutGroups();
	expect(groups.map(([group]) => group)).toEqual([
		"navigation",
		"article",
		"ai",
		"general",
	]);
	const ids: ShortcutId[] = groups.flatMap(([, ids]) => ids);
	expect(ids).toEqual(Object.keys(SHORTCUTS));
});
