// SPDX-License-Identifier: AGPL-3.0-only

import { useEffect } from "react";
import { whenIdle } from "../../lib/idle";
import { followInstalled, libraryFacts, useOfflineOn } from "./device";

/** Keeps the app and its articles on this device while offline reading is on,
    and deletes what a switch turned off elsewhere left: once the page is idle,
    so that it takes nothing from the first screen. */
export function useOfflineReading() {
	useEffect(followInstalled, []);
	const isOn = useOfflineOn();
	useEffect(() => {
		if (!isOn && !libraryFacts()) return;
		let stop: (() => void) | undefined;
		let isGone = false;
		const cancel = whenIdle(() => {
			import("./keepUp").then(
				({ keepUp, letGo }) => {
					if (isGone) return;
					if (isOn) stop = keepUp();
					else letGo().catch(() => {});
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
	}, [isOn]);
}
