// SPDX-License-Identifier: AGPL-3.0-only

import { describe, expect, test } from "vitest";
import { brokenRules } from "./passwordPolicy";

describe("brokenRules", () => {
	test("accepts a password that follows every rule", () => {
		expect(brokenRules("Feedora1", "reader")).toEqual(new Set());
	});

	test.each([
		["", ["length", "lowercase", "uppercase", "digit"]],
		["Feedor1", ["length"]],
		["FEEDORA1", ["lowercase"]],
		["feedora1", ["uppercase"]],
		["Feedoraa", ["digit"]],
		[`${"é".repeat(255)}A1`, ["length"]],
	])("%s breaks %s", (password, rules) => {
		expect(brokenRules(password, "reader")).toEqual(new Set(rules));
	});

	test("letters and digits of any script count", () => {
		expect(brokenRules("Éléphant٣", "reader")).toEqual(new Set());
	});

	test("counts characters, not UTF-16 units", () => {
		// 7 characters, 8 UTF-16 units.
		expect(brokenRules("Abcde1😀", "reader")).toEqual(new Set(["length"]));
	});

	test("compares NFKC forms, as the server", () => {
		// Fullwidth digit one is the digit 1 once normalized.
		expect(brokenRules("Feedora１", "reader")).toEqual(new Set());
	});

	test("must differ from the username, whatever the case and spaces", () => {
		expect(brokenRules("Reader123", " rEADER123 ")).toEqual(
			new Set(["not_username"]),
		);
		expect(brokenRules("Straße12", "STRASSE12")).toEqual(
			new Set(["not_username"]),
		);
	});
});
