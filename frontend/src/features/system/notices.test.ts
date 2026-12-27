// SPDX-License-Identifier: AGPL-3.0-only

import { describe, expect, it } from "vitest";
import { systemNeedsAttention, timeZoneDiffers } from "./notices";

const WINTER = Date.parse("2026-01-15T12:00:00Z");

describe("timeZoneDiffers", () => {
	it("is false for the same zone or another name of it", () => {
		expect(timeZoneDiffers("Europe/Paris", "Europe/Paris", WINTER)).toBe(false);
		expect(timeZoneDiffers("UTC", "Etc/UTC", WINTER)).toBe(false);
		expect(timeZoneDiffers("Europe/Kiev", "Europe/Kyiv", WINTER)).toBe(false);
	});

	it("is true for another offset", () => {
		expect(timeZoneDiffers("Europe/Paris", "America/New_York", WINTER)).toBe(
			true,
		);
	});

	it("is true when the offsets match only part of the year", () => {
		// Both at UTC+1 in winter; Lagos has no summer time.
		expect(timeZoneDiffers("Europe/Paris", "Africa/Lagos", WINTER)).toBe(true);
	});

	it("is true for a zone the browser doesn't know", () => {
		expect(timeZoneDiffers("Mars/Olympus_Mons", "UTC", WINTER)).toBe(true);
	});
});

describe("systemNeedsAttention", () => {
	const job = { name: "fetch", backlog: 0, failing: false };
	const kept = {
		secret_changed_at: null,
		embedding_model_changed: false,
		browser: "absent" as const,
		low_disk_free: null,
	};

	it("is false while every loop works and the zones match", () => {
		const status = { jobs: [job], time_zone: "UTC", ...kept };
		expect(systemNeedsAttention(status, "UTC", WINTER)).toBe(false);
	});

	it("is true when a loop's last pass failed", () => {
		const status = {
			jobs: [job, { ...job, failing: true }],
			time_zone: "UTC",
			...kept,
		};
		expect(systemNeedsAttention(status, "UTC", WINTER)).toBe(true);
	});

	it("is true when the disk is nearly full, or full", () => {
		const status = { jobs: [job], time_zone: "UTC", ...kept };
		for (const low_disk_free of [120_000_000, 0])
			expect(
				systemNeedsAttention({ ...status, low_disk_free }, "UTC", WINTER),
			).toBe(true);
	});

	it("is true when the time zones differ", () => {
		const status = { jobs: [job], time_zone: "Asia/Tokyo", ...kept };
		expect(systemNeedsAttention(status, "UTC", WINTER)).toBe(true);
	});

	it("is true when the secret key changed", () => {
		const status = {
			jobs: [job],
			time_zone: "UTC",
			...kept,
			secret_changed_at: "2026-11-10T18:00:00Z",
		};
		expect(systemNeedsAttention(status, "UTC", WINTER)).toBe(true);
	});

	it("is true when the embedding model changed", () => {
		const status = {
			jobs: [job],
			time_zone: "UTC",
			...kept,
			embedding_model_changed: true,
		};
		expect(systemNeedsAttention(status, "UTC", WINTER)).toBe(true);
	});

	it("is true when the signed-in browser stopped answering, not while absent", () => {
		const status = { jobs: [job], time_zone: "UTC", ...kept };
		expect(
			systemNeedsAttention(
				{ ...status, browser: "unreachable" },
				"UTC",
				WINTER,
			),
		).toBe(true);
		expect(
			systemNeedsAttention({ ...status, browser: "ready" }, "UTC", WINTER),
		).toBe(false);
	});
});
