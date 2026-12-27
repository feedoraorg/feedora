// SPDX-License-Identifier: AGPL-3.0-only

const UNITS = [
	[1e9, "gigabyte"],
	[1e6, "megabyte"],
	[1e3, "kilobyte"],
] as const;

/** A file size in the largest unit it reaches, as in "102.5 MB". */
export function formatSize(bytes: number, locale: string): string {
	const [divisor, unit] = UNITS.find(([size]) => bytes >= size) ?? [1, "byte"];
	return new Intl.NumberFormat(locale, {
		style: "unit",
		unit,
		maximumFractionDigits: 1,
	}).format(bytes / divisor);
}
