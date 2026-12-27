// SPDX-License-Identifier: AGPL-3.0-only

import type { Page } from "@playwright/test";

declare global {
	interface Window {
		/** The lock screen's handlers the app set, by action. */
		mediaHandlers: Record<string, MediaSessionActionHandler | null>;
	}
}

/** Records the Media Session handlers the app sets, so a test can press
    the lock screen's controls. */
export async function recordMediaSession(page: Page) {
	await page.addInitScript(() => {
		window.mediaHandlers = {};
		const session = navigator.mediaSession;
		const set = session.setActionHandler.bind(session);
		session.setActionHandler = (action, handler) => {
			window.mediaHandlers[action] = handler;
			set(action, handler);
		};
	});
}

/** Presses the lock screen's `action`. */
export async function pressMedia(
	page: Page,
	action: MediaSessionAction,
	details: Partial<MediaSessionActionDetails> = {},
) {
	await page.evaluate(
		([name, extra]) => window.mediaHandlers[name]?.({ action: name, ...extra }),
		[action, details] as const,
	);
}

/** The title the lock screen shows, if any. */
export function mediaTitle(page: Page) {
	return page.evaluate(() => navigator.mediaSession.metadata?.title ?? null);
}
