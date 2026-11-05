/** Whether a key press may run a single-key shortcut: a first press nothing
 * handled yet, no Ctrl, Alt or Meta held, and not typed into a text field or
 * a dialog, menu or list box. Shift is part of the key (`A`). */
export function isShortcutPress(event: KeyboardEvent): boolean {
	if (event.ctrlKey || event.altKey || event.metaKey || event.isComposing) {
		return false;
	}
	if (event.repeat || event.defaultPrevented) return false;
	// An element, or the document or window, which have no closest().
	const target = event.target as Partial<Element> | null;
	return !target?.closest?.(
		"input, textarea, select, [contenteditable]:not([contenteditable='false']), [role=dialog], [role=alertdialog], [role=menu], [role=listbox]",
	);
}
