// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import { LANGUAGES } from "../lib/i18n";
import en from "./en.json";

const FILES = import.meta.glob<Record<string, string>>("./*.json", {
	eager: true,
	import: "default",
});
const CATALOGS: Record<string, Record<string, string>> = Object.fromEntries(
	Object.entries(FILES)
		.map(([path, catalog]) => [path.slice(2, -5), catalog] as const)
		.filter(([language]) => language !== "en"),
);
const english: Record<string, string> = en;

const placeholders = (message: string) =>
	new Set([...message.matchAll(/\{(\w+)\}/g)].map((match) => match[1] ?? ""));

const FORM = /^(.+)\.(zero|one|two|few|many|other)$/;
// The counted messages, by the key plural() takes: each has .one and
// .other in English (providers.group.other is a name, not a form).
const COUNTED = new Set(
	Object.keys(english).flatMap((key) => {
		const base = key.slice(0, -6);
		return key.endsWith(".other") && `${base}.one` in english ? [base] : [];
	}),
);

// A language may need plural forms English doesn't, such as Arabic .two.
function englishFor(key: string): string | undefined {
	const base = FORM.exec(key)?.[1];
	return english[key] ?? (base ? english[`${base}.other`] : undefined);
}

// What a message may fill: English's, and for a plural form any of its
// message's forms and the count, since a language may say "21" where
// English says "one" (Russian picks .one for 21).
function fillable(key: string): Set<string> {
	const base = FORM.exec(key)?.[1];
	if (!base || !COUNTED.has(base)) return placeholders(english[key] ?? "");
	const names = new Set(["count"]);
	for (const [other, message] of Object.entries(english))
		if (FORM.exec(other)?.[1] === base)
			for (const name of placeholders(message)) names.add(name);
	return names;
}

test("every interface language has a catalog, and every catalog a language", () => {
	expect(Object.keys(CATALOGS).sort()).toEqual(
		LANGUAGES.filter((language) => language !== "en").sort(),
	);
});

for (const [language, catalog] of Object.entries(CATALOGS)) {
	const rules = new Intl.PluralRules(language);

	test(`${language} has every English message, and no other`, () => {
		const categories = rules.resolvedOptions().pluralCategories;
		for (const key of Object.keys(english)) {
			// A form the language never uses may be left out: Japanese has
			// no .one.
			const form = FORM.exec(key);
			if (form?.[1] && COUNTED.has(form[1])) {
				const category = form[2] as Intl.LDMLPluralRule;
				if (category !== "other" && !categories.includes(category)) continue;
			}
			expect(catalog, key).toHaveProperty([key]);
		}
		for (const key of Object.keys(catalog))
			expect(englishFor(key), key).toBeDefined();
	});

	test(`${language} has every plural form its rules choose for a count`, () => {
		for (const base of COUNTED)
			for (let count = 0; count <= 200; count++) {
				const form = `${base}.${rules.select(count)}`;
				expect(catalog, `${form} (${count})`).toHaveProperty([form]);
			}
	});

	test(`${language} uses only the placeholders English fills`, () => {
		for (const [key, message] of Object.entries(catalog)) {
			const filled = fillable(key);
			for (const name of placeholders(message)) {
				expect(filled.has(name), `${key}: {${name}}`).toBe(true);
			}
		}
	});

	test(`${language} writes its apostrophe as ’, never '`, () => {
		for (const [key, message] of Object.entries(catalog))
			expect(message, key).not.toContain("'");
	});

	test(`${language} says where Settings has the signed-in browser`, () => {
		expect(catalog["signIn.endedByItself"]).toContain(
			catalog["settings.account"],
		);
	});
}

// The summary tabs and the selected one's Listen and Regenerate share one
// line on a 360 px phone (product §5): 234 px for both labels, which the
// widest catalogs fill with 11 characters each.
test("the summary tabs' labels are short in every language", () => {
	for (const [language, catalog] of Object.entries({
		en: english,
		...CATALOGS,
	})) {
		for (const key of ["summary.tab.article", "summary.tab.discussion"]) {
			expect(
				[...(catalog[key] ?? "")].length,
				`${language} ${key}`,
			).toBeLessThanOrEqual(12);
		}
	}
});
