// SPDX-License-Identifier: AGPL-3.0-only

/** Moves the focus to the form's first field in error, once the errors of
    what was just sent have shown: the field, and its message read out with
    it, may be out of view, above the button that sent the form. Does nothing
    without one, or when the focus has left the form meanwhile. */
export function focusInvalid(form: HTMLFormElement) {
	// An answer's errors are drawn on the frame after it came.
	requestAnimationFrame(() =>
		requestAnimationFrame(() => {
			const active = document.activeElement;
			if (active !== document.body && !form.contains(active)) return;
			const field = form.querySelector<HTMLElement>("[aria-invalid='true']");
			field?.focus();
			field?.parentElement
				?.querySelector("[slot='errorMessage']")
				?.scrollIntoView({ block: "nearest" });
			// Safari leaves a field partly in view where it is on a focus.
			field?.scrollIntoView({ block: "nearest" });
		}),
	);
}
