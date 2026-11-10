import { afterEach, expect, test, vi } from "vitest";
import { storedLanguage } from "./language";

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
