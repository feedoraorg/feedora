import { expect, test } from "vitest";
import { isShortcutPress } from "./keys";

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

test("typing in a text field or a dialog is not a shortcut", () => {
	expect(
		isShortcutPress(press({ target: inField(true) as unknown as EventTarget })),
	).toBe(false);
});
