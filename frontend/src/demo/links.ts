// SPDX-License-Identifier: AGPL-3.0-only

import { t } from "../lib/i18n";
import { showToast } from "../ui/toasts";

/** Whether an address is one of the demo's invented sites, which don't exist:
    `.example` is kept for such names. */
export function isInvented(address: string | URL): boolean {
	return new URL(address, location.href).hostname.endsWith(".example");
}

/** A link to an invented site opens nothing, and says why, instead of an
    error page of the browser (architecture §4, Demo). */
export function stopInventedLinks() {
	const say = () => showToast(t("demo.invented"));
	const onClick = (event: MouseEvent) => {
		const link =
			event.target instanceof Element ? event.target.closest("a[href]") : null;
		// The context menu's click too comes as an auxclick.
		if (!link || event.button === 2) return;
		if (!isInvented((link as HTMLAnchorElement).href)) return;
		event.preventDefault();
		say();
	};
	addEventListener("click", onClick, true);
	addEventListener("auxclick", onClick, true);
	const open = window.open.bind(window);
	window.open = (address, ...rest) => {
		if (!address || !isInvented(address)) return open(address, ...rest);
		say();
		return null;
	};
}
