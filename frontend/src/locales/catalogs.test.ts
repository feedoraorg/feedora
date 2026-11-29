import { expect, test } from "vitest";
import en from "./en.json";
import fr from "./fr.json";

const CATALOGS: Record<string, Record<string, string>> = { fr };
const english: Record<string, string> = en;

const placeholders = (message: string) =>
	new Set([...message.matchAll(/\{(\w+)\}/g)].map((match) => match[1]));

// A language may need plural forms English doesn't, such as French .many.
function englishFor(key: string): string | undefined {
	const base = /^(.+)\.(zero|one|two|few|many)$/.exec(key)?.[1];
	return english[key] ?? (base ? english[`${base}.other`] : undefined);
}

for (const [language, catalog] of Object.entries(CATALOGS)) {
	test(`${language} has every English message, and no other`, () => {
		for (const key of Object.keys(english))
			expect(catalog, key).toHaveProperty([key]);
		for (const key of Object.keys(catalog))
			expect(englishFor(key), key).toBeDefined();
	});

	test(`${language} uses only the placeholders English fills`, () => {
		for (const [key, message] of Object.entries(catalog)) {
			const filled = placeholders(englishFor(key) ?? "");
			for (const name of placeholders(message)) {
				expect(filled.has(name), `${key}: {${name}}`).toBe(true);
			}
		}
	});
}

test("French writes its apostrophe as ’, never '", () => {
	for (const [key, message] of Object.entries(fr))
		expect(message, key).not.toContain("'");
});
