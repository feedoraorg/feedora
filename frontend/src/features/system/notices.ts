// SPDX-License-Identifier: AGPL-3.0-only

import type { Status } from "../../lib/apiTypes";

// Formatters are slow to create, and the sidebar checks on every render.
const formats = new Map<string, Intl.DateTimeFormat>();

function offsetFormat(timeZone: string): Intl.DateTimeFormat {
	let format = formats.get(timeZone);
	if (!format) {
		format = new Intl.DateTimeFormat("en-US", {
			timeZone,
			timeZoneName: "longOffset",
		});
		formats.set(timeZone, format);
	}
	return format;
}

let device: string | undefined;

/** The time zone this device used when the page loaded. */
export function deviceTimeZone(): string {
	device ??= Intl.DateTimeFormat().resolvedOptions().timeZone;
	return device;
}

// Half a year apart: one of the two is in summer time wherever it applies.
const HALF_YEAR = 182 * 24 * 60 * 60 * 1000;

function offsets(timeZone: string, now: number): string[] {
	const format = offsetFormat(timeZone);
	return [now, now + HALF_YEAR].map(
		(time) =>
			format.formatToParts(time).find((part) => part.type === "timeZoneName")
				?.value ?? "",
	);
}

/** Whether Feedora's time zone shows other times than the device's, now or
    in half a year. Two names for the same zone, such as UTC and Etc/UTC,
    don't differ. */
export function timeZoneDiffers(
	appZone: string,
	deviceZone: string,
	now: number,
): boolean {
	if (appZone === deviceZone) return false;
	try {
		const [app, device] = [offsets(appZone, now), offsets(deviceZone, now)];
		return app.some((offset, i) => offset !== device[i]);
	} catch {
		// A zone this browser doesn't know.
		return true;
	}
}

/** Whether the System link shows its dot: a loop's last pass failed, or a
    notice asks for something. */
export function systemNeedsAttention(
	status: Pick<
		Status,
		| "jobs"
		| "time_zone"
		| "secret_changed_at"
		| "embedding_model_changed"
		| "browser"
		| "low_disk_free"
	>,
	deviceZone: string,
	now: number,
): boolean {
	return (
		status.jobs.some((job) => job.failing) ||
		status.secret_changed_at !== null ||
		status.embedding_model_changed ||
		status.low_disk_free !== null ||
		status.browser === "unreachable" ||
		timeZoneDiffers(status.time_zone, deviceZone, now)
	);
}
