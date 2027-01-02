// SPDX-License-Identifier: AGPL-3.0-only

// Keeps the app and its articles on this device while the page is open. Loaded
// on demand, once offline reading is on.

import { deleteLibrary, updateLibrary } from "./library";

const EVERY = 15 * 60 * 1000;
// Coming back to the page updates too, unless it just did.
const AGAIN_AFTER = 60 * 1000;

/** Registers the service worker and passes it the files the page loaded
    before it, such as the language's catalog: it keeps what it serves. */
async function keepApp() {
	await navigator.serviceWorker.register("/sw.js");
	if (!navigator.serviceWorker.controller)
		await new Promise((resolve) =>
			navigator.serviceWorker.addEventListener("controllerchange", resolve, {
				once: true,
			}),
		);
	for (const { name } of performance.getEntriesByType("resource")) {
		const { origin, pathname } = new URL(name);
		if (origin === location.origin && pathname.startsWith("/assets/"))
			// Already in the browser's own cache.
			await fetch(pathname);
	}
}

/** Deletes the articles, the changes not sent and the app's files from this
    device. */
export async function letGo() {
	await deleteLibrary({ changes: true });
	const registrations = await navigator.serviceWorker.getRegistrations();
	await Promise.all(registrations.map((each) => each.unregister()));
	// The worker's own (worker.ts).
	const names = await caches.keys();
	await Promise.all(
		names
			.filter((name) => name.startsWith("feedora-app-"))
			.map((name) => caches.delete(name)),
	);
}

/** Updates the library now, on the way back to the page and every 15 minutes
    while it shows; returns the stop. A failure waits for the next time. */
export function keepUp(): () => void {
	// `npm run dev` has no worker.
	if (import.meta.env.PROD) keepApp().catch(() => {});
	let tried = 0;
	const update = (after: number) => {
		if (document.visibilityState !== "visible") return;
		if (Date.now() - tried < after) return;
		tried = Date.now();
		updateLibrary().catch(() => {});
	};
	const onVisible = () => update(AGAIN_AFTER);
	update(0);
	const timer = setInterval(update, EVERY, 0);
	document.addEventListener("visibilitychange", onVisible);
	return () => {
		clearInterval(timer);
		document.removeEventListener("visibilitychange", onVisible);
	};
}
