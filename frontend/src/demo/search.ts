// SPDX-License-Identifier: AGPL-3.0-only

// The demo's search (architecture §4, Demo), over the recorded articles.
import {
	matchesOf,
	type Searchable,
	searchable,
} from "../features/search/matches";
import type { Item, ItemRow, SearchPage } from "../lib/apiTypes";
import { type Lists, PAGE_SIZE } from "./lists";
import type { Marks } from "./marks";

const prepared = new WeakMap<ItemRow, Searchable>();

function wordsOf(row: ItemRow, item: Item | undefined): Searchable {
	const known = prepared.get(row);
	if (known) return known;
	const made = searchable(row.title, item?.text ?? null);
	prepared.set(row, made);
	return made;
}

/** A page of the articles matching `q`, as GET /api/search answers. */
export function search(
	data: Lists,
	marks: Marks,
	query: URLSearchParams,
	itemOf: (id: number) => Item | undefined,
): SearchPage {
	const articles = Object.values(data.rows).map((row) => {
		const item = itemOf(row.id);
		return {
			row: marks.apply(row),
			topics: item?.topics.map(({ id }) => id) ?? [],
			words: wordsOf(row, item),
		};
	});
	const matches = matchesOf(articles, query);
	const start = Number(query.get("cursor") ?? 0) || 0;
	const end = start + PAGE_SIZE;
	return {
		items: matches
			.slice(start, end)
			.map(({ row, snippet }) => ({ ...row, snippet: snippet() })),
		next_cursor: end < matches.length ? String(end) : null,
	};
}
