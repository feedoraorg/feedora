// SPDX-License-Identifier: AGPL-3.0-only

// The library's answers to the app's GET requests, in the server's place
// (reach.ts). Loaded on demand.

import type {
	Item,
	ItemPage,
	OfflineList,
	OfflineRow,
	Status,
} from "../../lib/apiTypes";
import { libraryFacts } from "./device";
import type { Answers } from "./library";
import {
	countRows,
	isKeptView,
	type ListQuery,
	listPage,
	neighborsOf,
} from "./lists";
import { read } from "./store";

// The server keeps the newest 500 articles in the list (offline/library.py).
const NEWEST = 500;

type Library = { list: OfflineList; answers: Answers };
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
	const kept = await library();
	if (!kept) return undefined;
	const { list, answers } = kept;
	const rows = list.items;
	const now = Date.now();
	const { pathname, searchParams } = new URL(url, location.origin);
	if (pathname === "/api/status") return status(kept);
	if (pathname in answers) return answers[pathname as keyof Answers];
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

/** The status as Feedora last gave it, with nothing under way. */
function status({ list, answers }: Library): Status {
	return {
		...answers["/api/status"],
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
function holdsAll({ list, answers }: Library, query: ListQuery, now: number) {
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
