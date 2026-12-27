// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import { isComposingPress, isShortcutPress } from "./keys";

// An element whose closest() answers for the given selector match.
function inField(isField: boolean) {
	return { closest: () => (isField ? {} : null) };
}

function press(init: Partial<KeyboardEvent>): KeyboardEvent {
	return { key: "z", target: inField(false), ...init } as KeyboardEvent;
}

test("a plain key press outside text fields is a shortcut", () => {
	expect(isShortcutPress(press({}))).toBe(true);
	expect(isShortcutPress(press({ shiftKey: true, key: "A" }))).toBe(true);
});

test("a press on the document itself is a shortcut", () => {
	expect(isShortcutPress(press({ target: {} as EventTarget }))).toBe(true);
	expect(isShortcutPress(press({ target: null }))).toBe(true);
});

test.each([
	"ctrlKey",
	"altKey",
	"metaKey",
	"isComposing",
	"repeat",
	"defaultPrevented",
] as const)("a press with %s is not a shortcut", (flag) => {
	expect(isShortcutPress(press({ [flag]: true }))).toBe(false);
});

test.each(["[role=dialog]", "[role=menu]", "[role=listbox]"])(
	"a press inside %s is not a shortcut",
	(role) => {
		const target = {
			closest: (selector: string) => (selector.includes(role) ? {} : null),
		};
		expect(
			isShortcutPress(press({ target: target as unknown as EventTarget })),
		).toBe(false);
	},
);

test("typing in a text field, dialog, menu or list box is not a shortcut", () => {
	expect(
		isShortcutPress(press({ target: inField(true) as unknown as EventTarget })),
	).toBe(false);
});

test("a press that confirms an input method's composition is composing", () => {
	expect(isComposingPress(press({ key: "Enter", isComposing: true }))).toBe(
		true,
	);
	// Safari: the composition has ended, the key code still tells.
	expect(isComposingPress(press({ key: "Enter", keyCode: 229 }))).toBe(true);
	expect(isComposingPress(press({ key: "Enter", keyCode: 13 }))).toBe(false);
});

test("a press on a checkbox is a shortcut: it takes only Space", () => {
	// A checkbox matches `input` alone, not `input:not([type=checkbox])`.
	const checkbox = {
		closest: (selector: string) =>
			selector.split(",").some((part) => part.trim() === "input") ? {} : null,
	};
	expect(
		isShortcutPress(press({ target: checkbox as unknown as EventTarget })),
	).toBe(true);
});

test("a press on a switch is not a shortcut", () => {
	const onSwitch = {
		closest: (selector: string) =>
			selector.includes("[role=switch]") ? {} : null,
	};
	expect(
		isShortcutPress(press({ target: onSwitch as unknown as EventTarget })),
	).toBe(false);
});
