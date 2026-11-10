import { expect, test } from "vitest";
import { packageVersion } from "./version";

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
