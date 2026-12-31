// SPDX-License-Identifier: AGPL-3.0-only

import { describe, expect, test } from "vitest";
import tokens from "./tokens.css?raw";

type Theme = "light" | "dark";

// --name: light-dark(#rrggbb, #rrggbb);
const pairPattern =
	/--([\w-]+):\s*light-dark\((#[0-9a-f]{6}),\s*(#[0-9a-f]{6})\);/g;

const colors = new Map<string, Record<Theme, string>>();
for (const [, name, light, dark] of tokens.matchAll(pairPattern)) {
	if (name && light && dark) colors.set(name, { light, dark });
}

function color(name: string, theme: Theme): string {
	const value = colors.get(name)?.[theme];
	if (!value) throw new Error(`--${name} is not a light-dark() hex pair`);
	return value;
}

// WCAG 2.2 relative luminance and contrast ratio.
function luminance(hex: string): number {
	const [r = 0, g = 0, b = 0] = [1, 3, 5].map((i) => {
		const c = Number.parseInt(hex.slice(i, i + 2), 16) / 255;
		return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
	});
	return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a: string, b: string): number {
	const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
	return ((hi ?? 0) + 0.05) / ((lo ?? 0) + 0.05);
}

// [foreground, background]
const textPairs = [
	["color-text", "color-bg"],
	["color-text", "color-bg-subtle"],
	["color-text", "color-bg-selected"],
	["color-text-muted", "color-bg"],
	["color-text-muted", "color-bg-subtle"],
	["color-text-muted", "color-bg-active"],
	// A search result's snippet, on the selected row, and its matches.
	["color-text-muted", "color-bg-selected"],
	["color-text", "color-accent-subtle"],
	// A link in the paragraph Listen reads.
	["color-accent", "color-accent-subtle"],
	["color-text", "color-highlight"],
	["color-text-read", "color-bg"],
	["color-text-read", "color-bg-selected"],
	["color-accent", "color-bg"],
	["color-accent-hover", "color-bg"],
	// Links and outlined buttons on a settings card.
	["color-accent", "color-bg-subtle"],
	["color-accent-hover", "color-bg-subtle"],
	["color-danger", "color-bg-subtle"],
	["color-accent-text", "color-accent"],
	["color-accent-text", "color-accent-hover"],
	["color-danger", "color-bg"],
	["color-danger", "color-danger-subtle"],
	["color-accent-text", "color-danger"],
	["color-accent-text", "color-danger-hover"],
	["color-text", "color-bg-hover"],
	["color-text", "color-bg-active"],
	["color-text", "color-code-bg"],
	["color-toast-text", "color-toast-bg"],
	["color-toast-action", "color-toast-bg"],
] as const;

// Icons, pressed and active icons, the focus ring, the star, the unread dot on
// a selected row, the off switch track and radio ring, the danger zone's card
// edge, and a text box's.
const nonTextPairs = [
	["color-icon", "color-bg"],
	["color-icon", "color-bg-subtle"],
	["color-icon", "color-bg-hover"],
	["color-accent", "color-bg"],
	["color-accent", "color-bg-subtle"],
	["color-accent", "color-bg-hover"],
	["color-accent", "color-bg-active"],
	["color-accent", "color-bg-selected"],
	["color-text-read", "color-bg"],
	["color-text-read", "color-bg-subtle"],
	// The danger zone's card edge.
	["color-danger", "color-bg"],
	["color-border-control", "color-bg"],
	["color-border-control", "color-bg-subtle"],
] as const;

describe.each(["light", "dark"] as const)("%s theme", (theme) => {
	test.each(textPairs)("text %s on %s meets 4.5:1", (fg, bg) => {
		expect(contrast(color(fg, theme), color(bg, theme))).toBeGreaterThanOrEqual(
			4.5,
		);
	});

	test.each(nonTextPairs)("%s on %s meets 3:1", (fg, bg) => {
		expect(contrast(color(fg, theme), color(bg, theme))).toBeGreaterThanOrEqual(
			3,
		);
	});
});

test("contrast matches the WCAG reference values", () => {
	expect(contrast("#000000", "#ffffff")).toBeCloseTo(21);
	expect(contrast("#ffffff", "#ffffff")).toBe(1);
	expect(contrast("#767676", "#ffffff")).toBeCloseTo(4.54, 2);
});

test("every color token is a light-dark() pair", () => {
	const declared = [...tokens.matchAll(/--(color-[\w-]+):/g)].map((m) => m[1]);
	const rgbPairs = ["color-scrim", "color-backdrop", "color-icon-plate"];
	const missing = declared.filter(
		(name) => name && !colors.has(name) && !rgbPairs.includes(name),
	);
	expect(missing).toEqual([]);
	expect(colors.size).toBeGreaterThan(20);
});
