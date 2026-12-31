// SPDX-License-Identifier: AGPL-3.0-only

// The article lists and search of the demo, computed in the browser from the
// recorded articles (architecture §4, Demo): their combinations of view,
// unread, order and page can't all be recorded, and they follow what the
// visitor marks.
import type {
	Counts,
	ItemPage,
	ItemRow,
	Neighbors,
	SearchPage,
	Similar,
	Status,
} from "../lib/apiTypes";
import type { Marks } from "./marks";

/** Every article's row by id, and each list's articles in order with its
    newest time, by `listKey`, as recorded. */
export type Lists = {
	rows: Record<string, ItemRow>;
	lists: Record<string, RecordedList>;
};

/** `others`: how many other articles of its story each row stands for, in
    this list; its rows without any aren't named. */
export type RecordedList = {
	ids: number[];
	newest: string | null;
	others?: Record<string, number>;
};

// As the server's (items/listing.py).
const PAGE_SIZE = 50;

function listKey(
	view: string,
	id: string | number | null,
	order: string,
): string {
	return `${view}:${id ?? ""}:${order}`;
}

function rowsOf(
	data: Lists,
	marks: Marks,
	view: string,
	id: string | null,
	order: string,
) {
	const list = data.lists[listKey(view, id, order)];
	if (!list) return null;
	const rows = list.ids
		.map((itemId) => data.rows[itemId])
		.filter((row): row is ItemRow => row !== undefined)
		.map((row) => ({
			...marks.apply(row),
			story_others: list.others?.[row.id] ?? 0,
		}));
	if (view !== "starred" && view !== "picked") return { rows, list };
	// Marks made here come first, as the newest; unmarked ones leave.
	const all = Object.values(data.rows).map((row) => marks.apply(row));
	const at = (row: ItemRow) => marks.markedAt.get(`${view}:${row.id}`) ?? 0;
	const added = all
		.filter((row) => row[view] && at(row) > 0)
		.sort((a, b) => at(b) - at(a));
	const kept = rows.filter((row) => row[view] && at(row) === 0);
	return { rows: [...added, ...kept], list };
}

/** A page of a list, as GET /api/items answers; null for a list not recorded. */
export function itemPage(
	data: Lists,
	marks: Marks,
	query: URLSearchParams,
): ItemPage | null {
	const view = query.get("view") ?? "stream";
	const found = rowsOf(
		data,
		marks,
		view,
		query.get("id"),
		query.get("order") ?? "newest",
	);
	if (!found) return null;
	const unread = query.get("unread") === "true";
	const rows = unread ? found.rows.filter((row) => !row.read) : found.rows;
	const start = Number(query.get("cursor") ?? 0) || 0;
	const end = start + PAGE_SIZE;
	return {
		items: rows.slice(start, end),
		next_cursor: end < rows.length ? String(end) : null,
		newest: found.list.newest,
	};
}

/** The articles like `itemId`, nearest first; null when not recorded. */
export function similar(
	data: Lists,
	marks: Marks,
	itemId: number,
): Similar | null {
	const found = rowsOf(data, marks, "similar", String(itemId), "");
	return found && { items: found.rows };
}

/** The articles before and after `itemId` in its list, as the reader's
    Previous and Next go: by its place in the whole list, so that an article
    just read still has its neighbors under Unread. */
export function neighbors(
	data: Lists,
	marks: Marks,
	itemId: number,
	query: URLSearchParams,
): Neighbors | null {
	const view = query.get("view") ?? "stream";
	const order = query.get("order") ?? "newest";
	const found = rowsOf(data, marks, view, query.get("id"), order);
	if (!found) return null;
	const unread = query.get("unread") === "true";
	const at = found.rows.findIndex((row) => row.id === itemId);
	const shown = (row: ItemRow | undefined) => row && (!unread || !row.read);
	const near = (step: number) => {
		if (at < 0) return null;
		for (let i = at + step; i >= 0 && i < found.rows.length; i += step) {
			const row = found.rows[i];
			if (row && shown(row)) return { id: row.id, title: row.title };
		}
		return null;
	};
	return { previous: near(-1), next: near(1) };
}

/** The ids of a list's articles listed up to `upTo`, for Mark all as read. */
export function listedUpTo(
	data: Lists,
	view: string,
	id: number | null,
	upTo: string,
): number[] {
	const list = data.lists[listKey(view, id, "newest")];
	return (list?.ids ?? []).filter((itemId) => {
		const row = data.rows[itemId];
		return row !== undefined && row.listed_at <= upTo;
	});
}

/** The status with its counts from the lists, as the visitor left them. */
export function status(data: Lists, marks: Marks, recorded: Status): Status {
	const unreadIn = (view: string, id: string | number | null) =>
		rowsOf(
			data,
			marks,
			view,
			id === null ? null : String(id),
			"newest",
		)?.rows.filter((row) => !row.read).length;
	const each = (view: string, counts: Counts["sources"]) =>
		counts.map((count) => ({
			...count,
			count: unreadIn(view, count.id) ?? count.count,
		}));
	const { unread } = recorded;
	return {
		...recorded,
		unread: {
			stream: unreadIn("stream", null) ?? unread.stream,
			today: unreadIn("today", null) ?? unread.today,
			sources: each("source", unread.sources),
			saved: each("saved", unread.saved),
			topics: each("topic", unread.topics),
			categories: each("category", unread.categories),
			trends: each("trend", unread.trends),
		},
		starred:
			rowsOf(data, marks, "starred", null, "newest")?.rows.length ??
			recorded.starred,
		picked:
			rowsOf(data, marks, "picked", null, "newest")?.rows.length ??
			recorded.picked,
		new: null,
	};
}

/** Lowercase, without accents, for matching. */
function folded(text: string): string {
	return text.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase();
}

/** Search: the articles whose title or text has every word of `q`, newest
    first, with a snippet around the first word found. */
export function search(
	data: Lists,
	marks: Marks,
	query: URLSearchParams,
	textOf: (id: number) => string,
): SearchPage {
	const words = folded(query.get("q") ?? "")
		.split(/\s+/)
		.filter(Boolean);
	const source = query.get("source");
	const matches = Object.values(data.rows)
		.filter(
			(row) => !source || row.sources.some(({ id }) => String(id) === source),
		)
		.map((row) => ({ row, text: textOf(row.id) }))
		.filter(({ row, text }) => {
			const haystack = folded(`${row.title}\n${text}`);
			return words.length > 0 && words.every((word) => haystack.includes(word));
		})
		.sort((a, b) => (a.row.listed_at < b.row.listed_at ? 1 : -1));
	const start = Number(query.get("cursor") ?? 0) || 0;
	const end = start + PAGE_SIZE;
	return {
		items: matches.slice(start, end).map(({ row, text }) => ({
			...marks.apply(row),
			snippet: snippet(text, words[0] ?? ""),
		})),
		next_cursor: end < matches.length ? String(end) : null,
	};
}

/** About 160 characters of `text` around `word`, with the word marked. */
function snippet(text: string, word: string) {
	const flat = text.replace(/\s+/g, " ");
	const at = folded(flat).indexOf(word);
	if (at < 0 || !word) return [{ text: flat.slice(0, 160), match: false }];
	const start = Math.max(0, at - 60);
	return [
		{ text: `${start > 0 ? "…" : ""}${flat.slice(start, at)}`, match: false },
		{ text: flat.slice(at, at + word.length), match: true },
		{ text: `${flat.slice(at + word.length, at + 100)}…`, match: false },
	];
}
