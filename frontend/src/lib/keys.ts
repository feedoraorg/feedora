// SPDX-License-Identifier: AGPL-3.0-only

/** Whether a key press may run a single-key shortcut: a first press nothing
 * handled yet, no Ctrl, Alt or Meta held, and not typed into a text field or
 * a dialog, menu or list box (a checkbox takes only Space; a switch still counts as a field). Shift is part of
 * the key (`A`). */
export function isShortcutPress(event: KeyboardEvent): boolean {
	if (event.ctrlKey || event.altKey || event.metaKey || event.isComposing) {
		return false;
	}
	if (event.repeat || event.defaultPrevented) return false;
	// An element, or the document or window, which have no closest().
	const target = event.target as Partial<Element> | null;
	return !target?.closest?.(
		"input:not([type=checkbox]), [role=switch], textarea, select, [contenteditable]:not([contenteditable='false']), [role=dialog], [role=alertdialog], [role=menu], [role=listbox]",
	);
}

/** Whether a key press confirms what an input method composes (Japanese,
 * Chinese, Korean) rather than acting on the field: its Enter must not submit
 * or save. Safari ends the composition before that keydown, which then has
 * only its keyCode 229 to tell it. */
export function isComposingPress(event: KeyboardEvent): boolean {
	return event.isComposing || event.keyCode === 229;
}
