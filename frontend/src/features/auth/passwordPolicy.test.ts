// SPDX-License-Identifier: AGPL-3.0-only

import { describe, expect, test } from "vitest";
import { brokenRules } from "./passwordPolicy";

describe("brokenRules", () => {
	test("accepts 15 characters of any kind", () => {
		expect(brokenRules("feedora at home", "reader")).toEqual(new Set());
		expect(brokenRules("é".repeat(256), "reader")).toEqual(new Set());
	});

	test.each(["", "Feedora1", "feedora at hom", "é".repeat(257)])(
		"%s breaks the length rule",
		(password) => {
			expect(brokenRules(password, "reader")).toEqual(new Set(["length"]));
		},
	);

	test("counts characters, not UTF-16 units", () => {
		// 14 characters, 15 UTF-16 units.
		expect(brokenRules("feedora at ho😀", "reader")).toEqual(
			new Set(["length"]),
		);
	});

	test("compares NFKC forms, as the server", () => {
		// The ligature is two letters once normalized.
		expect(brokenRules("ﬀeedora at hom", "reader")).toEqual(new Set());
	});

	test("must differ from the username, whatever the case and spaces", () => {
		expect(brokenRules("Reader of Papers", " rEADER OF pAPERS ")).toEqual(
			new Set(["not_username"]),
		);
		expect(brokenRules("Straße nach Rom", "STRASSE NACH ROM")).toEqual(
			new Set(["not_username"]),
		);
	});
});
