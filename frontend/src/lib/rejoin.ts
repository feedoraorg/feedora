// SPDX-License-Identifier: AGPL-3.0-only

/** When a stream with `rejoin` (`useChatStream`) follows its job again:
    apart from the stream, so that only the digests' code loads it. */

/** How long a lost digest stream waits before each try to follow it again,
    then for the page to be in view (architecture §12, Writing): a phone
    back from the background may have no network for a moment. */
export const REJOIN_WAITS = [0, 1000, 2000, 4000, 8000, 15000, 30000];

/** Waits `ms`, then for the page to be in view; rejects once `signal`
    aborts. */
export function waited(ms: number, signal: AbortSignal): Promise<void> {
	return new Promise((resolve, reject) => {
		const done = () => {
			clearTimeout(timer);
			document.removeEventListener("visibilitychange", visible);
			signal.removeEventListener("abort", aborted);
		};
		const visible = () => {
			if (document.visibilityState === "hidden") return;
			done();
			resolve();
		};
		const aborted = () => {
			done();
			reject(signal.reason);
		};
		const timer = setTimeout(() => {
			document.addEventListener("visibilitychange", visible);
			visible();
		}, ms);
		signal.addEventListener("abort", aborted);
	});
}

/** Whether to follow it again after `tried` tries, once waited: not once
    its tries are spent, or `signal` aborts. */
export function rejoinWait(
	tried: number,
	signal: AbortSignal,
): Promise<boolean> {
	const ms = REJOIN_WAITS[tried];
	if (ms === undefined) return Promise.resolve(false);
	return waited(ms, signal).then(
		() => true,
		() => false,
	);
}
