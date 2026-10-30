import { expect, test } from "vitest";
import { format, hasMessage, t } from "./i18n";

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
	expect(hasMessage("error.source_exists")).toBe(false);
	expect(hasMessage("toString")).toBe(false);
});
