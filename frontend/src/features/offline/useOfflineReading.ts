// SPDX-License-Identifier: AGPL-3.0-only

import { useEffect } from "react";
import { whenIdle } from "../../lib/idle";
import { isOfflineOn } from "./device";

/** Keeps the app and its articles on this device while offline reading is on:
    once the page is idle, so that it takes nothing from the first screen. */
export function useOfflineReading() {
	useEffect(() => {
		if (!isOfflineOn()) return;
		let stop: (() => void) | undefined;
		let isGone = false;
		const cancel = whenIdle(() => {
			import("./keepUp").then(
				({ keepUp }) => {
					if (!isGone) stop = keepUp();
				},
				() => {
					// Not loaded: the next visit keeps it.
				},
			);
		});
		return () => {
			isGone = true;
			cancel();
			stop?.();
		};
	}, []);
}
