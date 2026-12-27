// SPDX-License-Identifier: AGPL-3.0-only

// The server's rules (auth/passwords.py), checked while typing. The server
// checks again and has the last word.

export const PASSWORD_RULES = [
	"length",
	"lowercase",
	"uppercase",
	"digit",
	"not_username",
] as const;

export type PasswordRule = (typeof PASSWORD_RULES)[number];

const MIN_LENGTH = 8;
const MAX_LENGTH = 256;

/** The rules `password` breaks, none once it is accepted. Like the server, it
    compares NFKC forms and counts characters, not UTF-16 units. */
export function brokenRules(
	password: string,
	username: string,
): Set<PasswordRule> {
	const normalized = password.normalize("NFKC");
	const length = [...normalized].length;
	const broken = new Set<PasswordRule>();
	if (length < MIN_LENGTH || length > MAX_LENGTH) broken.add("length");
	if (!/\p{Ll}/u.test(normalized)) broken.add("lowercase");
	if (!/\p{Lu}/u.test(normalized)) broken.add("uppercase");
	if (!/\p{Nd}/u.test(normalized)) broken.add("digit");
	if (fold(normalized) === fold(username.trim().normalize("NFKC")))
		broken.add("not_username");
	return broken;
}

/** Close to Python's casefold(), which the server compares with: "ß" and
    "SS" match. */
function fold(text: string): string {
	return text.toUpperCase().toLowerCase();
}
