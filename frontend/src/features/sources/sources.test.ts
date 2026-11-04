import { expect, test } from "vitest";
import { hasMessage } from "../../lib/i18n";
import { sourceState, WARNING_AFTER } from "./sources";

const now = Date.parse("2026-11-02T12:00:00Z");
const ago = (ms: number) => new Date(now - ms).toISOString();

test("a source failing for 3 days shows a warning, not before", () => {
	const failing = (since: string | null) =>
		sourceState({ status: "active", error_since: since }, now);
	expect(failing(null)).toBeNull();
	expect(failing(ago(WARNING_AFTER - 1000))).toBeNull();
	expect(failing(ago(WARNING_AFTER))).toBe("failing");
});

test("paused and gone sources show their status, failing or not", () => {
	for (const status of ["paused", "gone"] as const) {
		expect(sourceState({ status, error_since: null }, now)).toBe(status);
		expect(sourceState({ status, error_since: ago(WARNING_AFTER) }, now)).toBe(
			status,
		);
	}
});

// The problems of /api/sources/preview and /api/sources (sources/routes.py).
test.each([
	"unsupported_url",
	"no_feed_found",
	"source_unreachable",
	"source_exists",
	"several_feeds",
])("adding a source shows %s in the app's words", (code) => {
	expect(hasMessage(`error.${code}`)).toBe(true);
});
