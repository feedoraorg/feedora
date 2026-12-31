// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import { matchingSites, type SupportedSite, siteName } from "./supported";

const site = (
	id: SupportedSite["id"],
	name: string,
	example: string,
): SupportedSite => ({
	id,
	name,
	group: "direct",
	kind: "rss",
	example,
	docs: "supported-sites/",
	turned_off: false,
});
const SITES = [
	site("feeds", "Server name", "example.com/feed.xml"),
	site("github", "GitHub", "github.com/owner/repository"),
	site("other", "Server name", "example.com/name"),
];
const found = (typed: string) => matchingSites(SITES, typed).map((s) => s.id);

test("a brand keeps its name, any other row has the interface's", () => {
	expect(SITES.map(siteName)).toEqual([
		"Feeds and podcasts",
		"GitHub",
		"Other sites",
	]);
});

test("finds a site by its name, its address or what it adds", () => {
	expect(found("  ")).toEqual(["feeds", "github", "other"]);
	expect(found("GITHUB")).toEqual(["github"]);
	expect(found("other")).toEqual(["other"]);
	expect(found("podcast")).toEqual(["feeds"]);
	expect(found("repository")).toEqual(["github"]);
	expect(found("nothing like it")).toEqual([]);
});
