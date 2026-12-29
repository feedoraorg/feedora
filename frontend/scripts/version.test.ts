// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import { buildVersion, packageVersion } from "./version";

// The server reports its version as Python's packaging normalizes it, so the
// bundle must carry the same string or the app offers a reload for ever.
test("a release keeps its version", () => {
	expect(packageVersion("0.1.0")).toBe("0.1.0");
	expect(packageVersion("1.12.3")).toBe("1.12.3");
});

test("a pre-release takes Python's normalized form", () => {
	expect(packageVersion("0.1.0-rc.1")).toBe("0.1.0rc1");
	expect(packageVersion("0.2.0-rc.12")).toBe("0.2.0rc12");
	expect(packageVersion("0.2.0-beta.2")).toBe("0.2.0b2");
	expect(packageVersion("0.2.0-alpha.1")).toBe("0.2.0a1");
});

test("a version Python would write differently is refused", () => {
	expect(() => packageVersion("0.1.0-preview")).toThrow();
	expect(() => packageVersion("0.1")).toThrow();
	// Python drops leading zeros, so the two would differ.
	expect(() => packageVersion("0.1.0-rc.01")).toThrow();
	expect(() => packageVersion("01.2.3")).toThrow();
});

test("an edge build carries the version it was given, as written", () => {
	expect(buildVersion("0.8.0-edge.612", "0.7.0")).toBe("0.8.0-edge.612");
});

test("any other build carries pyproject's version", () => {
	expect(buildVersion(undefined, "0.7.0")).toBe("0.7.0");
	expect(buildVersion("", "0.8.0-rc.1")).toBe("0.8.0rc1");
});

test("the demo carries the version its recorded server reports", () => {
	expect(buildVersion("0.8.0", "0.9.0")).toBe("0.8.0");
	expect(buildVersion("0.8.0rc1", "0.9.0")).toBe("0.8.0rc1");
});

test("a given version the server never reports is refused", () => {
	expect(() => buildVersion("0.8.0-rc.1", "0.7.0")).toThrow();
	expect(() => buildVersion("0.8.0-edge.01", "0.7.0")).toThrow();
	expect(() => buildVersion("edge", "0.7.0")).toThrow();
});
