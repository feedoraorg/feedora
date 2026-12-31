// SPDX-License-Identifier: AGPL-3.0-only

/** Brings what Tab moves the focus to clear of the sticky bars, as its
    `scroll-margin` asks (Shell, Bar and Dialog module CSS). Safari leaves out
    that margin on a focus: a field already in its pane stayed behind the
    dialog's buttons. Nothing moves in a browser that scrolled it already. */
export function keepTabInView() {
	let isTabbing = false;
	const set = (event: KeyboardEvent) => {
		isTabbing = event.type === "keydown" && event.key === "Tab";
	};
	addEventListener("keydown", set, true);
	addEventListener("keyup", set, true);
	addEventListener("focusin", ({ target }) => {
		if (isTabbing && target instanceof Element)
			target.scrollIntoView({ block: "nearest" });
	});
}
