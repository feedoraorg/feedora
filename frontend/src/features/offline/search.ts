// SPDX-License-Identifier: AGPL-3.0-only

// The search of the kept articles, as the server's words find them. Nothing
// is indexed: their texts are read at the first search, in less than a second
// on a phone, then each search takes some milliseconds.

import type { Item, OfflineRow, SearchPage } from "../../lib/apiTypes";
import { matchesOf, type Searchable, searchable } from "../search/matches";
import { libraryFacts } from "./device";
import { itemRow } from "./lists";
import { read } from "./store";

// The texts prepared before the page may answer a key press.
const AT_ONCE = 50;

type Texts = Map<number, Searchable>;
let loaded: { of: string; texts: Promise<Texts> } | undefined;

/** The texts kept, read again once an update changed them. */
function keptTexts(): Promise<Texts> {
	const { at, articles } = libraryFacts() ?? {};
	const of = `${at} ${articles}`;
	if (loaded?.of !== of) {
		const texts = readTexts();
		loaded = { of, texts };
		// Not kept as the answer to the next search.
		texts.catch(() => {
			if (loaded?.texts === texts) loaded = undefined;
		});
	}
	return loaded.texts;
}

async function readTexts(): Promise<Texts> {
	const items =
		(await read<Item[]>("articles", (store) => store.getAll())) ?? [];
	const texts: Texts = new Map();
	for (const [n, { id, title, text }] of items.entries()) {
		if (n % AT_ONCE === AT_ONCE - 1)
			await new Promise((resolve) => setTimeout(resolve));
		texts.set(id, searchable(title, text));
	}
	return texts;
}

/** What GET /api/search finds of `rows`, in one page. Unless the device keeps
    every article (`isWhole`), an empty cursor follows it: the server's first
    page, for what isn't kept. */
export async function searchKept(
	rows: readonly OfflineRow[],
	query: URLSearchParams,
	isWhole: boolean,
): Promise<SearchPage | undefined> {
	// Any other page is the server's alone.
	if (query.has("cursor")) return undefined;
	const texts = await keptTexts();
	const articles = rows.flatMap((row) => {
		const words = texts.get(row.id);
		return words ? [{ row, topics: row.topics, words }] : [];
	});
	return {
		items: matchesOf(articles, query).map(({ row, snippet }) => ({
			...itemRow(row),
			snippet: snippet(),
		})),
		next_cursor: isWhole ? null : "",
	};
}
