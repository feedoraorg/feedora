// SPDX-License-Identifier: AGPL-3.0-only

const ACCENTS = /[\u0300-\u036f]/g;

/** `text` as a box that narrows a list compares it: case and accents aside,
    as in the search, and Turkish's İ and ı as i, since a name such as IGN
    or Instagram is typed with either. */
export function matchKey(text: string): string {
	return text
		.normalize("NFD")
		.replace(ACCENTS, "")
		.toLowerCase()
		.replaceAll("ı", "i");
}

let collator: Intl.Collator | undefined;
let collated = "";

/** `named` in the interface language's alphabetical order, in which É comes
    with E, and Ä after Z in Swedish. */
export function byName<T extends { name: string }>(named: readonly T[]): T[] {
	const { lang } = document.documentElement;
	if (!collator || collated !== lang) {
		collator = new Intl.Collator(lang, { sensitivity: "base" });
		collated = lang;
	}
	const { compare } = collator;
	return named.toSorted((a, b) => compare(a.name, b.name));
}
