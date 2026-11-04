/** The sections of Settings, in menu order; `/settings#<id>` opens one. */
export const SECTIONS = ["reading"] as const;

export type Section = (typeof SECTIONS)[number];

/** The section a URL's hash names, or null for none or an unknown one. */
export function sectionOf(hash: string): Section | null {
	return SECTIONS.find((section) => section === hash) ?? null;
}
