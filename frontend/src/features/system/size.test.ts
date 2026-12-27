// SPDX-License-Identifier: AGPL-3.0-only

import { describe, expect, it } from "vitest";
import { formatSize } from "./size";

describe("formatSize", () => {
	it.each([
		[0, "0 byte"],
		[999, "999 byte"],
		[1000, "1 kB"],
		[48_250, "48.3 kB"],
		[102_500_000, "102.5 MB"],
		[2_000_000_000, "2 GB"],
	])("%d bytes reads %s", (bytes, text) => {
		expect(formatSize(bytes, "en-US")).toBe(text);
	});

	it("follows the locale", () => {
		// French puts a narrow no-break space before the unit.
		expect(formatSize(102_500_000, "fr-FR")).toBe("102,5\u202fMo");
	});
});
