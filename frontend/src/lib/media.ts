// SPDX-License-Identifier: AGPL-3.0-only

import { useSyncExternalStore } from "react";

/** The phone layout, as in Shell.module.css: one pane at a time. */
export const PHONE = "(width < 768px)";

/** Whether the media query matches, updated as it changes. */
export function useMediaQuery(query: string): boolean {
	return useSyncExternalStore(
		(listener) => {
			const list = matchMedia(query);
			list.addEventListener("change", listener);
			return () => list.removeEventListener("change", listener);
		},
		() => matchMedia(query).matches,
	);
}
