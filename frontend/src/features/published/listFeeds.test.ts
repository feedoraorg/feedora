// SPDX-License-Identifier: AGPL-3.0-only

import { describe, expect, it } from "vitest";
import { feedAddress } from "./listFeeds";

describe("feedAddress", () => {
	it("writes a relative address on the browser's own origin", () => {
		expect(feedAddress("/feeds/abc", "https://feedora.example.com")).toBe(
			"https://feedora.example.com/feeds/abc",
		);
	});

	it("keeps the address FEEDORA_PUBLIC_URL makes absolute", () => {
		expect(
			feedAddress("https://feedora.example.com/feeds/abc", "http://10.0.0.2"),
		).toBe("https://feedora.example.com/feeds/abc");
	});
});
