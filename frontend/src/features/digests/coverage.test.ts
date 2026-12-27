// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import { coverage } from "./coverage";

const FOUND = {
	articles: 4,
	stories: 3,
	headlines: 0,
	left_out: 0,
	tokens: 2400,
	cost: null,
	asks: false,
};

test("a digest's coverage says first how many stories it takes, then how", () => {
	expect(coverage(FOUND, false, "en-US")).toEqual([
		"Covers 3 stories (4 unread articles).",
	]);
	expect(
		coverage({ ...FOUND, stories: 1, articles: 1 }, false, "en-US"),
	).toEqual(["Covers 1 story (1 unread article)."]);
	expect(coverage({ ...FOUND, headlines: 1 }, false, "en-US")).toEqual([
		"Covers 3 stories (4 unread articles): 2 with a section, 1 in brief.",
	]);
	expect(coverage({ ...FOUND, headlines: 3 }, false, "en-US")).toEqual([
		"Covers 3 stories (4 unread articles): all in brief.",
	]);
});

test("past the cap, the counts add up and the left out, on a line of their own, say what to do", () => {
	const big = { ...FOUND, articles: 2855, stories: 2830, headlines: 54 };
	// 46 + 54 covered, and 2,730 left out of 2,830 stories.
	expect(coverage({ ...big, left_out: 2730 }, false, "en-US")).toEqual([
		"Covers 100 of 2,830 stories (2,855 unread articles): 46 with a section, 54 in brief.",
		"Not covered: 2,730 stories. Mark this digest as read, then write another.",
	]);
	// Picked takes read articles too, and its left out stay picked.
	expect(
		coverage(
			{ ...FOUND, articles: 130, stories: 120, headlines: 54, left_out: 20 },
			true,
			"en-US",
		),
	).toEqual([
		"Covers 100 of 120 stories (130 articles): 46 with a section, 54 in brief.",
		"Not covered: 20 stories. They stay picked for the next digest.",
	]);
});
