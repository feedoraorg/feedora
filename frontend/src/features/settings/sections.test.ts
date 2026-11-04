import { expect, test } from "vitest";
import { SECTIONS, sectionOf } from "./sections";

test("finds the section a hash names", () => {
	for (const section of SECTIONS) expect(sectionOf(section)).toBe(section);
	expect(sectionOf("")).toBeNull();
	expect(sectionOf("account")).toBeNull();
	expect(sectionOf("Reading")).toBeNull();
});
