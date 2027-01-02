// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
// Written by the server's own search: backend/tests/test_offline_search.py.
import server from "../../../../backend/tests/fixtures/offline_search.json";
import type { ItemRow } from "../../lib/apiTypes";
import { matchesOf, searchable } from "./matches";

const articles = server.articles.map((article) => ({
	row: article as unknown as ItemRow,
	topics: [],
	words: searchable(article.title, article.text),
}));

test.each(Object.entries(server.found))(
	"%j finds what the server does",
	(q, { rows, latest_starred }) => {
		const found = matchesOf(articles, new URLSearchParams({ q }));
		expect(found.map(({ row, snippet }) => [row.id, snippet()])).toEqual(rows);
		const query = new URLSearchParams({ q, order: "latest", starred: "true" });
		const latest = matchesOf(articles, query);
		expect(latest.map(({ row }) => row.id)).toEqual(latest_starred);
	},
);
