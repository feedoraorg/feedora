import { expect, test } from "vitest";
import { format, formatLocale, hasMessage, t } from "./i18n";

test("t returns the English string", () => {
	expect(t("app.name")).toBe("Feedora");
});

test("format fills every placeholder", () => {
	expect(format("{count} new · Refresh", { count: 3 })).toBe("3 new · Refresh");
	expect(format("{a} and {b}, {a} again", { a: "x", b: "y" })).toBe(
		"x and y, x again",
	);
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

test("formatLocale keeps the language and takes the browser's region and hours", () => {
	expect(formatLocale("en", "fr-FR")).toBe("en-FR-u-hc-h23");
	expect(formatLocale("en", "en-GB")).toBe("en-GB-u-hc-h23");
	expect(formatLocale("en", "en-US")).toBe("en-US-u-hc-h12");
});

test("formatLocale gives a browser language without a region its likely one", () => {
	expect(formatLocale("en", "fr")).toBe("en-FR-u-hc-h23");
	expect(formatLocale("en", "en")).toBe("en-US-u-hc-h12");
});

test("formatLocale keeps the browser's hours where English has no data for its region", () => {
	const locale = formatLocale("en", "pt-BR");
	expect(locale).toBe("en-BR-u-hc-h23");
	const date = new Intl.DateTimeFormat(locale, {
		timeStyle: "short",
		timeZone: "UTC",
	});
	expect(date.format(Date.parse("2026-11-03T22:30:00Z"))).toBe("22:30");
});

test("formatLocale keeps the language alone for an invalid browser language", () => {
	expect(formatLocale("en", "")).toBe("en");
	expect(formatLocale("en", "not a tag")).toBe("en");
});
