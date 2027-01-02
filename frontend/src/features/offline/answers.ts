// SPDX-License-Identifier: AGPL-3.0-only

// The library's answers to the app's GET requests, in the server's place
// (reach.ts). Loaded on demand.

import type {
	Counts,
	Item,
	ItemPage,
	OfflineList,
	OfflineRow,
	Source,
	Status,
} from "../../lib/apiTypes";
import { keptChanges } from "./changes";
import { libraryFacts } from "./device";
import type { Answers } from "./library";
import {
	articlesOf,
	countRows,
	isKeptView,
	type ListQuery,
	listPage,
	neighborsOf,
	withChanges,
} from "./lists";
import { searchKept } from "./search";
import { read } from "./store";

// The server keeps the newest 500 articles in the list (offline/library.py).
const NEWEST = 500;

type Kept = {
	list: OfflineList;
	answers: Answers;
	/** The list's articles with the changes made here since. */
	rows: OfflineRow[];
};
type Library = Omit<Kept, "rows">;
let loaded: { at: number; library: Promise<Library | undefined> } | undefined;

/** The list and the answers kept, read once per update. */
function library(): Promise<Library | undefined> {
	const at = libraryFacts()?.at ?? 0;
	if (loaded?.at !== at) {
		const list = read<OfflineList>("kept", (store) => store.get("list"));
		const answers = read<Answers>("kept", (store) => store.get("answers"));
		loaded = {
			at,
			library: Promise.all([list, answers]).then(
				([list, answers]) => list && answers && { list, answers },
			),
		};
	}
	return loaded.library;
}

/** What Feedora would answer to a GET of `url`, from what is kept; undefined
    when only Feedora knows. */
export async function answer(url: string): Promise<unknown> {
	const [library_, changes] = await Promise.all([library(), keptChanges()]);
	if (!library_) return undefined;
	const { list, answers } = library_;
	const kept = { ...library_, rows: withChanges(list.items, changes) };
	const { rows } = kept;
	const now = Date.now();
	const { pathname, searchParams } = new URL(url, location.origin);
	if (pathname === "/api/status") return status(kept, now);
	if (pathname in answers) return answers[pathname as keyof Answers];
	if (pathname === "/api/search")
		return searchKept(rows, searchParams, rows.length < NEWEST);
	const view = searchParams.get("view") ?? "stream";
	const query: ListQuery = {
		view,
		id: Number(searchParams.get("id")) || null,
		unread: searchParams.get("unread") === "true",
		order: searchParams.get("order") ?? "newest",
		cursor: searchParams.get("cursor"),
	};
	const sources = answers["/api/sources"];
	if (pathname === "/api/items") {
		if (!isKeptView(view)) return undefined;
		const isWhole = holdsAll(kept, query, now);
		// In the newest first, the older ones kept as starred or picked would hide
		// those missing between them once Feedora is back.
		const hasGap =
			!isWhole &&
			query.order === "newest" &&
			view !== "starred" &&
			view !== "picked";
		const page = listPage(
			hasGap ? rows.slice(0, NEWEST) : rows,
			sources,
			query,
			{ isWhole, now },
		);
		return page
			? ({ ...page, newest: list.newest } satisfies ItemPage)
			: undefined;
	}
	const [, id, neighbors] =
		/^\/api\/items\/(\d+)(\/neighbors)?$/.exec(pathname) ?? [];
	const row = rows.find((row) => row.id === Number(id));
	if (!row) return undefined;
	if (!neighbors) return article(row, rows);
	return isKeptView(view)
		? neighborsOf(rows, sources, row, query, now)
		: undefined;
}

/** The unread articles kept of a view; undefined when only Feedora knows. */
export async function keptUnread(view: string, id: number | null) {
	const [kept, changes] = await Promise.all([library(), keptChanges()]);
	if (!kept || !isKeptView(view)) return undefined;
	const rows = withChanges(kept.list.items, changes);
	const sources = kept.answers["/api/sources"];
	return articlesOf(rows, sources, { view, id, unread: true }, Date.now());
}

/** The status as Feedora last gave it, with the counts as the changes made
    here leave them, and nothing under way. */
function status({ list, answers, rows }: Kept, now: number): Status {
	const before = answers["/api/status"];
	const sources: Source[] = answers["/api/sources"];
	/** `count` less what was read here since. */
	const left = (count: number, view: string, id: number | null = null) => {
		const countIn = (rows: readonly OfflineRow[]) =>
			countRows(rows, sources, { view, id, unread: true }, now);
		return Math.max(0, count + countIn(rows) - countIn(list.items));
	};
	const leftOf = (view: string, counts: Counts["sources"], ids: number[]) =>
		ids
			.map((id) => {
				const count = counts.find((each) => each.id === id)?.count ?? 0;
				return { id, count: left(count, view, id) };
			})
			.filter(({ count }) => count > 0);
	const idsOf = (key: "/api/topics" | "/api/categories") =>
		answers[key].map(({ id }) => id);
	const marks = (mark: "starred" | "picked") =>
		before[mark] +
		rows.filter((row) => row[mark]).length -
		list.items.filter((row) => row[mark]).length;
	const { unread } = before;
	return {
		...before,
		unread: {
			...unread,
			stream: left(unread.stream, "stream"),
			today: left(unread.today, "today"),
			sources: leftOf(
				"source",
				unread.sources,
				sources.map(({ id }) => id),
			),
			topics: leftOf("topic", unread.topics, idsOf("/api/topics")),
			categories: leftOf(
				"category",
				unread.categories,
				idsOf("/api/categories"),
			),
		},
		starred: marks("starred"),
		picked: marks("picked"),
		// This page runs: it has nothing to reload.
		version: import.meta.env.FEEDORA_VERSION,
		newest: list.newest,
		new: null,
		new_unread: null,
		jobs: [],
		low_disk_free: null,
		writing_digest: null,
	};
}

/** Whether the device keeps every article the view listed. */
function holdsAll({ list, answers }: Kept, query: ListQuery, now: number) {
	const rows = list.items;
	const { view, id, unread } = query;
	const { starred, picked, unread: counts } = answers["/api/status"];
	if (rows.length < NEWEST) return true;
	const count = countRows(rows, answers["/api/sources"], query, now);
	if (view === "starred") return count >= starred;
	if (view === "picked") return count >= picked;
	if (view === "today") {
		const day = new Date(now - 24 * 60 * 60 * 1000).toISOString();
		return (rows[NEWEST - 1]?.listed_at ?? "") < day;
	}
	if (!unread) return false;
	if (view === "stream") return count >= counts.stream;
	const views =
		view === "source"
			? counts.sources
			: view === "topic"
				? counts.topics
				: counts.categories;
	return count >= (views.find((each) => each.id === id)?.count ?? 0);
}

/** The article as the reader shows it, in the state its row says. */
async function article(
	row: OfflineRow,
	rows: readonly OfflineRow[],
): Promise<Item | undefined> {
	const item = await read<Item>("articles", (store) => store.get(row.id));
	if (!item) return undefined;
	const { read: isRead, starred, picked, feedback } = row;
	const states = new Map(rows.map((each) => [each.id, each.read]));
	return {
		...item,
		read: isRead,
		starred,
		picked,
		feedback,
		story: item.story.map((member) => ({
			...member,
			read: states.get(member.id) ?? member.read,
		})),
	};
}
