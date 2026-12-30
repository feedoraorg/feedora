// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import type { Settings } from "../../lib/apiTypes";
import {
	FETCH_INTERVALS,
	intervalLabel,
	isResetConfirmed,
	isShorter,
	KEEP_AUDIO_DAYS,
	KEEP_TEXT_DAYS,
	placeOf,
	SECTIONS,
	SUMMARIES_PER_DAY,
} from "./sections";

test("finds the section a hash names", () => {
	for (const section of SECTIONS) {
		expect(placeOf(section)).toEqual({ section, anchor: null });
	}
	expect(placeOf("")).toBeNull();
	expect(placeOf("dangerzone")).toBeNull();
	expect(placeOf("Data")).toBeNull();
	// A name every object has is no group.
	expect(placeOf("constructor")).toBeNull();
});

test("finds the group a hash names, in its section", () => {
	expect(placeOf("providers")).toEqual({ section: "ai", anchor: "providers" });
	expect(placeOf("models")).toEqual({ section: "ai", anchor: "models" });
	expect(placeOf("language")).toEqual({
		section: "appearance",
		anchor: "language",
	});
	expect(placeOf("browser")).toEqual({
		section: "account",
		anchor: "browser",
	});
	expect(placeOf("reading")).toEqual({ section: "data", anchor: "reading" });
	expect(placeOf("danger")).toEqual({ section: "data", anchor: "danger" });
	expect(placeOf("filters")).toEqual({
		section: "sources",
		anchor: "filters",
	});
	expect(placeOf("hidden")).toEqual({ section: "sources", anchor: "hidden" });
});

test("offers every fetch interval the API accepts", () => {
	// A missing interval fails to compile: every key of the record is required.
	const offered: Record<Settings["fetch_interval_minutes"], true> = {
		15: true,
		30: true,
		60: true,
		120: true,
		360: true,
		720: true,
	};
	expect(FETCH_INTERVALS.map(String)).toEqual(Object.keys(offered));
});

test("names the fetch intervals", () => {
	expect(FETCH_INTERVALS.map(intervalLabel)).toEqual([
		"15 min",
		"30 min",
		"1 h",
		"2 h",
		"6 h",
		"12 h",
	]);
});

test("confirms a reset only once the word is typed", () => {
	expect(isResetConfirmed("reset")).toBe(true);
	expect(isResetConfirmed(" Reset ")).toBe(true);
	expect(isResetConfirmed("")).toBe(false);
	expect(isResetConfirmed("rese")).toBe(false);
	expect(isResetConfirmed("reset all")).toBe(false);
});

test("offers every period the API accepts and asks only before a shorter one", () => {
	const offered: Record<Settings["keep_text_days"], true> = {
		0: true,
		182: true,
		365: true,
		730: true,
	};
	expect([...KEEP_TEXT_DAYS]).toEqual(Object.keys(offered).map(Number));
	expect(isShorter(0, 365)).toBe(true);
	expect(isShorter(730, 182)).toBe(true);
	expect(isShorter(182, 365)).toBe(false);
	expect(isShorter(365, 0)).toBe(false);
	expect(isShorter(365, 365)).toBe(false);
});

test("offers every daily limit of automatic summaries the API accepts", () => {
	// A missing limit fails to compile: every key of the record is required.
	const offered: Record<Settings["automatic_summaries_per_day"], true> = {
		0: true,
		5: true,
		10: true,
		25: true,
		50: true,
		100: true,
	};
	expect(SUMMARIES_PER_DAY.map(String).sort()).toEqual(
		Object.keys(offered).sort(),
	);
});

test("offers every audio period the API accepts and asks only before a shorter one", () => {
	const offered: Record<Settings["audio_keep_days"], true> = {
		0: true,
		7: true,
		30: true,
		91: true,
		365: true,
	};
	expect([...KEEP_AUDIO_DAYS].sort((a, b) => a - b)).toEqual(
		Object.keys(offered).map(Number),
	);
	// 0 is Forever: the longest period.
	expect(isShorter(0, 365)).toBe(true);
	expect(isShorter(365, 7)).toBe(true);
	expect(isShorter(7, 0)).toBe(false);
	expect(isShorter(7, 30)).toBe(false);
	expect(isShorter(30, 30)).toBe(false);
	expect(isShorter(0, 0)).toBe(false);
});
