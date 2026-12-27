// SPDX-License-Identifier: AGPL-3.0-only

/** Runs `task` once the browser is idle, within 5 s; returns the cancel. */
export function whenIdle(task: () => void): () => void {
	if (typeof requestIdleCallback === "undefined") {
		const timer = setTimeout(task, 2000);
		return () => clearTimeout(timer);
	}
	const idle = requestIdleCallback(task, { timeout: 5000 });
	return () => cancelIdleCallback(idle);
}
