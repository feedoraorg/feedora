// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import { AUTO_LOCALE } from "../../lib/i18n";
import {
	automatic,
	hourCycleOptions,
	languageOptions,
	REGIONS,
	regionOptions,
	timeZoneOptions,
} from "./regions";

test("offers every two-letter region Intl names, once each", () => {
	const names = new Intl.DisplayNames("en", {
		type: "region",
		fallback: "none",
	});
	expect(REGIONS).toHaveLength(250);
	expect(new Set(REGIONS).size).toBe(REGIONS.length);
	for (const region of REGIONS) {
		expect(region).toMatch(/^[A-Z]{2}$/);
		expect(names.of(region)).toBeDefined();
	}
	// Former and grouping codes are left out.
	for (const code of ["UK", "SU", "EU", "UN", "ZZ"]) {
		expect(REGIONS).not.toContain(code);
	}
});

test("Automatic names the region and time format it took from the browser", () => {
	expect(automatic("en", AUTO_LOCALE, "fr-FR")).toEqual({
		region: "FR",
		hourCycle: "h23",
	});
	// A chosen region gives Automatic its usual time format.
	expect(
		automatic("en", { region: "GB", hour_cycle: "auto" }, "en-US"),
	).toEqual({ region: "US", hourCycle: "h23" });
	expect(regionOptions("en", "FR", "auto")[0]).toEqual({
		id: "auto",
		label: "Automatic (France)",
	});
	expect(hourCycleOptions("h23").map((option) => option.label)).toEqual([
		"Automatic (24-hour)",
		"12-hour",
		"24-hour",
	]);
	expect(hourCycleOptions("h12")[0]?.label).toBe("Automatic (12-hour)");
});

test("lists the regions by name after Automatic", () => {
	const options = regionOptions("en", undefined, "GB");
	expect(options[0]).toEqual({ id: "auto", label: "Automatic" });
	const labels = options.slice(1).map((option) => option.label);
	expect(labels).toEqual([...labels].sort((a, b) => a.localeCompare(b, "en")));
	expect(options).toContainEqual({ id: "GB", label: "United Kingdom" });
});

test("keeps a stored region that isn't listed, so the select shows it", () => {
	const options = regionOptions("en", "FR", "EU");
	expect(options).toContainEqual({ id: "EU", label: "European Union" });
	expect(options).toHaveLength(REGIONS.length + 2);
});

test("names each interface language in itself", () => {
	expect(languageOptions("fr")).toEqual([
		{ id: "auto", label: "Automatic (Français)" },
		{ id: "id", label: "Bahasa Indonesia" },
		{ id: "cs", label: "Čeština" },
		{ id: "de", label: "Deutsch" },
		{ id: "en", label: "English" },
		{ id: "es", label: "Español" },
		{ id: "fr", label: "Français" },
		{ id: "it", label: "Italiano" },
		{ id: "nl", label: "Nederlands" },
		{ id: "pl", label: "Polski" },
		{ id: "pt", label: "Português" },
		{ id: "sv", label: "Svenska" },
		{ id: "vi", label: "Tiếng Việt" },
		{ id: "tr", label: "Türkçe" },
		{ id: "ru", label: "Русский" },
		{ id: "ar", label: "العربية" },
		{ id: "hi", label: "हिन्दी" },
		{ id: "ko", label: "한국어" },
		{ id: "ja", label: "日本語" },
		{ id: "zh-Hans", label: "简体中文" },
		{ id: "zh-Hant", label: "繁體中文" },
	]);
});

test("lists the browser's time zones with spaces, UTC and a stored one", () => {
	const options = timeZoneOptions("Mars/Olympus");
	expect(options).toContainEqual({
		id: "America/New_York",
		label: "America/New York",
	});
	expect(options).toContainEqual({ id: "UTC", label: "UTC" });
	expect(options).toContainEqual({ id: "Mars/Olympus", label: "Mars/Olympus" });
	const ids = options.map((option) => option.id);
	expect(ids).toEqual([...ids].sort());
	expect(new Set(ids).size).toBe(ids.length);
});
