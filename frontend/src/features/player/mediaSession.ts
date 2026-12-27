// SPDX-License-Identifier: AGPL-3.0-only

import { useEffect, useRef } from "react";

export type MediaHandlers = Partial<
	Record<MediaSessionAction, MediaSessionActionHandler>
>;

/** The lock screen's and the headset's controls for what plays, where the
    browser has them (architecture §12): `title` as Feedora's, and
    `handlers`, which may change on each render; the set of actions is what
    registers them again. */
export function useMediaSession(title: string, handlers: MediaHandlers): void {
	const current = useRef(handlers);
	current.current = handlers;
	const actions = Object.keys(handlers).sort().join(" ");

	useEffect(() => {
		if (!("mediaSession" in navigator)) return;
		const session = navigator.mediaSession;
		session.metadata = new MediaMetadata({ title, artist: "Feedora" });
		const names = actions.split(" ") as MediaSessionAction[];
		for (const action of names) {
			try {
				session.setActionHandler(action, (details) =>
					current.current[action]?.(details),
				);
			} catch {
				// An action this browser doesn't know.
			}
		}
		return () => {
			session.metadata = null;
			for (const action of names) {
				try {
					session.setActionHandler(action, null);
				} catch {}
			}
		};
	}, [title, actions]);
}
