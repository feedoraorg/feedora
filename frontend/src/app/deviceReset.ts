// SPDX-License-Identifier: AGPL-3.0-only

// Reset this device's settings, and Reset all settings reaching every device
// (architecture §6, Settings resets).

/** The time of the last Reset all settings this device followed. */
const RESET_AT_KEY = "feedora.resetAt";

/** What a reset of this device's settings leaves: where audio stopped
    (progress, not a choice), copies of the account's settings and caches,
    and the reset time itself. */
function isKept(key: string): boolean {
	return (
		key.startsWith("feedora.player.digest.") ||
		key.startsWith("feedora.player.episode.") ||
		[
			"feedora.language",
			"feedora.locale",
			"feedora.cjkFonts",
			"feedora.library",
			RESET_AT_KEY,
		].includes(key)
	);
}

/** Forgets every choice this browser keeps for Feedora; whether it kept
    any. Blocked storage keeps nothing. */
export function forgetDeviceChoices(): boolean {
	try {
		const forgotten = Object.keys(localStorage).filter(
			(key) => key.startsWith("feedora.") && !isKept(key),
		);
		for (const key of forgotten) localStorage.removeItem(key);
		return forgotten.length > 0;
	} catch {
		return false;
	}
}

/** Follows the account's last Reset all settings, `resetAt`: a device that
    hasn't yet forgets its choices and keeps the time. True when the page
    must reload for the defaults to apply everywhere. */
export function followSettingsReset(resetAt: string | null): boolean {
	if (resetAt === null) return false;
	try {
		if (localStorage.getItem(RESET_AT_KEY) === resetAt) return false;
		localStorage.setItem(RESET_AT_KEY, resetAt);
	} catch {
		return false;
	}
	return forgetDeviceChoices();
}

/** Reloads the page, once the Back that closes an open dialog or drawer has
    landed: that Back would cancel a reload started before it. */
export function reloadPage() {
	if (history.state?.overlay)
		addEventListener("popstate", () => location.reload(), { once: true });
	else location.reload();
}
