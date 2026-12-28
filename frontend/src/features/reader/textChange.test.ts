// SPDX-License-Identifier: AGPL-3.0-only

import { describe, expect, it } from "vitest";
import type { Item } from "../../lib/apiTypes";
import { textChanges, withNewText } from "./textChange";

describe("textChanges", () => {
	it("offers the feed text when the reader shows another", () => {
		expect(
			textChanges({ has_feed_text: true, content_from: "page" }, true),
		).toEqual(["useFeedText", "refetch"]);
		expect(
			textChanges({ has_feed_text: true, content_from: "none" }, false),
		).toEqual(["useFeedText"]);
	});

	it("leaves out the feed text when it is shown or there is none", () => {
		for (const content_from of ["feed", "fallback"] as const) {
			expect(textChanges({ has_feed_text: true, content_from }, true)).toEqual([
				"refetch",
			]);
		}
		expect(
			textChanges({ has_feed_text: false, content_from: "page" }, true),
		).toEqual(["refetch"]);
	});

	it("doesn't re-fetch a Hacker News post that is its own page", () => {
		const post = { has_feed_text: true, content_from: "feed" } as const;
		const shown = { author: "ada", posted_at: null, text: "post" } as const;
		expect(
			textChanges({ ...post, hacker_news: { ...shown, link: null } }, true),
		).toEqual([]);
		expect(
			textChanges(
				{ ...post, hacker_news: { ...shown, link: "not_loaded" } },
				true,
			),
		).toEqual(["refetch"]);
	});

	it("re-fetches web pages only", () => {
		expect(
			textChanges({ has_feed_text: false, content_from: "pdf" }, false),
		).toEqual([]);
	});
});

describe("withNewText", () => {
	const item = {
		id: 1,
		text: "Old",
		read: true,
		starred: true,
		picked: true,
		feedback: 1,
	} as Item;

	it("keeps the state as loaded", () => {
		const changed = {
			...item,
			text: "New",
			read: false,
			starred: false,
			picked: false,
		};
		expect(withNewText(item, { ...changed, feedback: null })).toEqual({
			...item,
			text: "New",
		});
	});

	it("takes the answer when the article isn't loaded", () => {
		expect(withNewText(undefined, item)).toBe(item);
	});
});
