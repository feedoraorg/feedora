// SPDX-License-Identifier: AGPL-3.0-only

import { afterEach, expect, test, vi } from "vitest";
import { automaticToSave, storedLanguage } from "./language";

afterEach(() => {
	vi.unstubAllGlobals();
});

test("reads the interface language setting this device last saw", () => {
	for (const [value, expected] of [
		["fr", "fr"],
		["auto", "auto"],
		[null, null],
		["FR", null],
		["fr-FR", null],
	] as const) {
		vi.stubGlobal("localStorage", { getItem: () => value });
		expect(storedLanguage(), String(value)).toBe(expected);
	}
});

test("saves the language Automatic chose here once a start, when it differs", () => {
	// Nothing while the language is chosen, already saved, or unknown.
	expect(automaticToSave("fr", null, "fr")).toBeNull();
	expect(automaticToSave("auto", "fr", "fr")).toBeNull();
	expect(automaticToSave("auto", null, "fi", "fi")).toBeNull();
	// Nor the English shown in place of a catalog that didn't load.
	expect(automaticToSave("auto", "ar", "en", "ar")).toBeNull();
	expect(automaticToSave("auto", null, "fr", "fr")).toBe("fr");
	// Once a start: another device's save doesn't start a back and forth.
	expect(automaticToSave("auto", "en", "fr", "fr")).toBeNull();
});
