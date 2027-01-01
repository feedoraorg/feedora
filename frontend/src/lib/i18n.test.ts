// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import en from "../locales/en.json";
import fr from "../locales/fr.json";
import {
	AUTO_LOCALE,
	format,
	formatLocale,
	hasMessage,
	interfaceLanguage,
	listOf,
	plural,
	sentences,
	setCatalog,
	setNumberLocale,
	t,
} from "./i18n";

test("t returns the English string", () => {
	expect(t("app.name")).toBe("Feedora");
});

test("format fills every placeholder", () => {
	expect(format("{count} new · Refresh", { count: 3 })).toBe("3 new · Refresh");
	expect(format("{a} and {b}, {a} again", { a: "x", b: "y" })).toBe(
		"x and y, x again",
	);
});

test("a number is written in the regional format's digits, a text as it is", () => {
	try {
		setNumberLocale("ar-EG");
		expect(format("{n} · {percent}%", { n: 12345, percent: 27 })).toBe(
			"١٢٬٣٤٥ · ٢٧%",
		);
		expect(format("{key}", { key: "1234" })).toBe("1234");
		setNumberLocale("fr-FR");
		expect(plural("reader.left", 1234)).toContain("1\u202f234");
	} finally {
		setNumberLocale("en-US");
	}
});

test("format leaves a placeholder without a value visible", () => {
	expect(format("{count} new", {})).toBe("{count} new");
});

test("format ignores inherited properties", () => {
	expect(format("{toString}", {})).toBe("{toString}");
});

test("hasMessage tells catalog keys from other strings", () => {
	expect(hasMessage("app.name")).toBe(true);
	expect(hasMessage("error.not_a_code")).toBe(false);
	expect(hasMessage("toString")).toBe(false);
});

const auto = AUTO_LOCALE;

test("formatLocale keeps the language and takes the browser's region and hours", () => {
	expect(formatLocale("en", auto, "fr-FR")).toBe("en-FR-u-hc-h23");
	expect(formatLocale("en", auto, "en-GB")).toBe("en-GB-u-hc-h23");
	expect(formatLocale("en", auto, "en-US")).toBe("en-US-u-hc-h12");
	// The browser's hours, not the region's: Canadian French is 24-hour.
	expect(formatLocale("en", auto, "fr-CA")).toBe("en-CA-u-hc-h23");
});

test("formatLocale gives a browser language without a region its likely one", () => {
	expect(formatLocale("en", auto, "fr")).toBe("en-FR-u-hc-h23");
	expect(formatLocale("en", auto, "en")).toBe("en-US-u-hc-h12");
});

test("formatLocale keeps the browser's hours where English has no data for its region", () => {
	const locale = formatLocale("en", auto, "pt-BR");
	expect(locale).toBe("en-BR-u-hc-h23");
	const date = new Intl.DateTimeFormat(locale, {
		timeStyle: "short",
		timeZone: "UTC",
	});
	expect(date.format(Date.parse("2026-11-03T22:30:00Z"))).toBe("22:30");
});

test("formatLocale takes the interface language's likely region for an invalid browser language", () => {
	expect(formatLocale("en", auto, "")).toBe("en-US-u-hc-h12");
	expect(formatLocale("en", auto, "not a tag")).toBe("en-US-u-hc-h12");
});

test("formatLocale gives a chosen region its own usual hours", () => {
	const region = (region: string) => ({ ...auto, region });
	// Not the browser's 12-hour.
	expect(formatLocale("en", region("GB"), "en-US")).toBe("en-GB-u-hc-h23");
	expect(formatLocale("en", region("FR"), "en-US")).toBe("en-FR-u-hc-h23");
	expect(formatLocale("en", region("US"), "fr-FR")).toBe("en-US-u-hc-h12");
	// From Portuguese, where English has no Brazilian data.
	expect(formatLocale("en", region("BR"), "en-US")).toBe("en-BR-u-hc-h23");
});

test("formatLocale takes a chosen time format over the region's", () => {
	expect(formatLocale("en", { ...auto, hour_cycle: "h12" }, "fr-FR")).toBe(
		"en-FR-u-hc-h12",
	);
	expect(formatLocale("en", { region: "US", hour_cycle: "h23" }, "fr-FR")).toBe(
		"en-US-u-hc-h23",
	);
	const date = new Intl.DateTimeFormat(
		formatLocale("en", { region: "FR", hour_cycle: "h12" }, "en-US"),
		{
			dateStyle: "medium",
			timeStyle: "short",
			timeZone: "UTC",
		},
	);
	expect(date.format(Date.parse("2026-11-10T09:36:00Z"))).toBe(
		"10 Nov 2026, 9:36 am",
	);
});

test("plural picks the language's form, else .other, with the count filled", () => {
	expect(plural("system.articles", 1)).toBe("1 article");
	expect(plural("system.articles", 0)).toBe("0 articles");
	expect(plural("system.articles", 1234, { count: "1,234" })).toBe(
		"1,234 articles",
	);
	expect(plural("list.markAll", 2, { view: "Stream" })).toBe(
		"2 unread articles in Stream will be marked as read.",
	);
});

test("every plural form of a message has its .other", () => {
	const keys = Object.keys(en);
	for (const key of keys) {
		const base = /^(.+)\.(zero|one|two|few|many)$/.exec(key)?.[1];
		if (base) expect(keys, key).toContain(`${base}.other`);
	}
});

test("interfaceLanguage takes the setting, else the browser's first with a catalog", () => {
	expect(interfaceLanguage("fr", ["en-US"])).toBe("fr");
	expect(interfaceLanguage("en", ["fr-FR"])).toBe("en");
	expect(interfaceLanguage("auto", ["fr-CA", "en"])).toBe("fr");
	expect(interfaceLanguage("auto", ["fi-FI", "fr"])).toBe("fr");
	expect(interfaceLanguage("auto", ["de-DE", "fr"])).toBe("de");
	expect(interfaceLanguage("auto", ["pt-PT"])).toBe("pt");
	expect(interfaceLanguage("auto", ["fi-FI", "eo"])).toBe("en");
	expect(interfaceLanguage("auto", [])).toBe("en");
	// A language this Feedora has no catalog for, stored by a newer one.
	expect(interfaceLanguage("fi", ["fr"])).toBe("fr");
});

test("a catalog writes the interface in its language, with its plural rules", () => {
	try {
		setCatalog("fr", { ...fr, "app.name": "" });
		expect(t("list.markAll.cancel")).toBe("Annuler");
		// French counts 0 as one.
		expect(plural("system.articles", 0)).toBe("0 article");
		expect(plural("system.articles", 2)).toBe("2 articles");
		// A message the catalog lacks is English.
		setCatalog("fr", { "list.retry": "Réessayer" });
		expect(t("list.markAll.cancel")).toBe("Cancel");
		expect(t("list.retry")).toBe("Réessayer");
	} finally {
		setCatalog("en", {});
	}
	expect(plural("system.articles", 0)).toBe("0 articles");
});

test("sentences joins as the interface language does, leaving out empty ones", () => {
	expect(sentences("Writing…", false, "It's slow.")).toBe(
		"Writing… It's slow.",
	);
	expect(sentences("Alone.", null)).toBe("Alone.");
	expect(sentences()).toBe("");
	try {
		setCatalog("ja", { "sentences.join": "{first}{next}" });
		expect(sentences("書いています。", "時間がかかっています。")).toBe(
			"書いています。時間がかかっています。",
		);
	} finally {
		setCatalog("en", {});
	}
});

test("listOf lists names as the interface language does", () => {
	expect(listOf(["A"])).toBe("A");
	expect(listOf(["A", "B", "C"])).toBe("A, B, and C");
	try {
		setCatalog("fr", fr);
		expect(listOf(["A", "B", "C"])).toBe("A, B et C");
	} finally {
		setCatalog("en", {});
	}
});
