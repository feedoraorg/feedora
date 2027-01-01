// SPDX-License-Identifier: AGPL-3.0-only

import { afterEach, expect, test, vi } from "vitest";
import { byName, matchKey } from "./names";

afterEach(() => vi.unstubAllGlobals());

test("a typed name matches whatever its case, accents and Turkish i's", () => {
	for (const [name, typed] of [
		["École", "ecole"],
		["Cafe\u0301", "café"],
		["İnternet sitesi", "internet"],
		["İnternet sitesi", "İNTERNET"],
		["IGN", "ign"],
		["Işık", "ISIK"],
		["カギ", "カギ".normalize("NFD")],
	] as const)
		expect(matchKey(name).includes(matchKey(typed)), name).toBe(true);
	expect(matchKey("カギ")).not.toBe(matchKey("カキ"));
});

test("names are in the interface language's order", () => {
	const named = (...names: string[]) => names.map((name) => ({ name }));
	const sorted = (lang: string, ...names: string[]) => {
		vi.stubGlobal("document", { documentElement: { lang } });
		return byName(named(...names)).map(({ name }) => name);
	};
	const names = ["Zulu", "École", "avion", "Ängel"];
	expect(sorted("fr", ...names)).toEqual(["Ängel", "avion", "École", "Zulu"]);
	expect(sorted("sv", ...names)).toEqual(["avion", "École", "Zulu", "Ängel"]);
});
