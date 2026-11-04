import { expect, test } from "vitest";
import type { Settings } from "../../lib/apiTypes";
import {
	FETCH_INTERVALS,
	intervalLabel,
	SECTIONS,
	sectionOf,
} from "./sections";

test("finds the section a hash names", () => {
	for (const section of SECTIONS) expect(sectionOf(section)).toBe(section);
	expect(sectionOf("")).toBeNull();
	expect(sectionOf("account")).toBeNull();
	expect(sectionOf("Reading")).toBeNull();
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
