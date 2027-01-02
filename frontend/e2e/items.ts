// SPDX-License-Identifier: AGPL-3.0-only

import type { Item } from "../src/lib/apiTypes";

/** An article of Le Monde as the reader loads it: unread, with no summary. */
export function item(id: number): Item {
	return {
		id,
		title: `Article ${id}`,
		url: `https://feedora.example.com/${id}`,
		author: null,
		published_at: "2026-11-03T09:30:00Z",
		first_seen_at: "2026-11-03T09:45:00Z",
		listed_at: "2026-11-03T09:30:00Z",
		sources: [
			{ id: 1, title: "Le Monde", comments_url: null, comments_site: null },
		],
		text: `The text of article ${id}.`,
		content_from: "page",
		text_removed: false,
		page_blocked: null,
		has_feed_text: false,
		own_text: false,
		media: null,
		lang: "en",
		expected_seconds: 2,
		read: false,
		starred: false,
		picked: false,
		feedback: null,
		summary: null,
		has_discussion: false,
		discussion_summary: null,
		translations: [],
		story: [],
		topics: [],
		highlights: [],
	};
}
