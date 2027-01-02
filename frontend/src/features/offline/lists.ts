// SPDX-License-Identifier: AGPL-3.0-only

// The lists of the kept articles, as the server gives them (listing.py): the
// same order, one row per story and the same cursors, so that a list begun on
// one goes on with the other. lists.test.ts checks them against the server's.

import type {
	ItemPage,
	Neighbors,
	OfflineRow,
	Source,
} from "../../lib/apiTypes";

import type { KeptChange } from "./changes";

const PAGE_SIZE = 50;
const DAY = 24 * 60 * 60 * 1000;

/** What a list request asks for, as its query string says it. */
export type ListQuery = {
	view: string;
	id: number | null;
	unread: boolean;
	order: string;
	cursor: string | null;
};

/** A row's place: its sort key, then its id. */
type Place = [key: number | string, id: number];

const byCode = (a: number | string, b: number | string) =>
	a < b ? -1 : a > b ? 1 : 0;

/** Ascending. In Top, a date (an article without a score) is under any score. */
function comparePlaces([a, x]: Place, [b, y]: Place): number {
	if (typeof a !== typeof b) return typeof a === "number" ? 1 : -1;
	return byCode(a, b) || x - y;
}

const isMark = (view: string) => view === "starred" || view === "picked";

function placeOf(row: OfflineRow, { view, order }: ListQuery): Place {
	if (view === "starred") return [row.starred_at ?? "", row.id];
	if (view === "picked") return [row.picked_at ?? "", row.id];
	return [
		order === "top" && row.score !== null ? row.score : row.listed_at,
		row.id,
	];
}

/** Whether the kept articles can tell what the view holds. */
export const isKeptView = (view: string) =>
	[
		"stream",
		"today",
		"source",
		"category",
		"topic",
		"starred",
		"picked",
	].includes(view);

/** The view's articles, in no order; `now` is for Today. */
export function articlesOf(
	rows: readonly OfflineRow[],
	sources: readonly Source[],
	{ view, id, unread }: Pick<ListQuery, "view" | "id" | "unread">,
	now: number,
): OfflineRow[] {
	const from = (keeps: (source: Source) => boolean) => {
		const ids = new Set(sources.filter(keeps).map(({ id }) => id));
		return (row: OfflineRow) => row.sources.some(({ id }) => ids.has(id));
	};
	const inStream = sources.every(({ in_stream }) => in_stream)
		? () => true
		: from(({ in_stream }) => in_stream);
	// As stored: to the second.
	const since = `${new Date(now - DAY).toISOString().slice(0, 19)}Z`;
	const keeps = {
		stream: inStream,
		today: (row: OfflineRow) => row.listed_at >= since && inStream(row),
		source: from((source) => source.id === id),
		category: from(({ category_id }) => category_id === id),
		topic: (row: OfflineRow) => id !== null && row.topics.includes(id),
		starred: (row: OfflineRow) => row.starred_at !== null,
		picked: (row: OfflineRow) => row.picked_at !== null,
	}[view];
	if (!keeps) return [];
	return rows.filter((row) => keeps(row) && !(unread && row.read));
}

/** One row per story: its first article or, when the view doesn't hold it,
    the earliest; in Top, the best ranked. */
function storyRows(rows: OfflineRow[], query: ListQuery): OfflineRow[] {
	const shown = new Map<number, OfflineRow>();
	const isBefore = (a: OfflineRow, b: OfflineRow) =>
		query.order === "top"
			? comparePlaces(placeOf(a, query), placeOf(b, query)) > 0
			: a.id === a.story ||
				(b.id !== b.story &&
					comparePlaces([a.listed_at, a.id], [b.listed_at, b.id]) < 0);
	for (const row of rows) {
		// Not matched to a story yet: alone.
		const story = row.story ?? -row.id;
		const other = shown.get(story);
		if (!other || isBefore(row, other)) shown.set(story, row);
	}
	return [...shown.values()];
}

/** The view's rows in its order. */
function listed(
	rows: readonly OfflineRow[],
	sources: readonly Source[],
	query: ListQuery,
	now: number,
): { row: OfflineRow; place: Place }[] {
	const articles = articlesOf(rows, sources, query, now);
	const isOldest = query.order === "oldest";
	return (isMark(query.view) ? articles : storyRows(articles, query))
		.map((row) => ({ row, place: placeOf(row, query) }))
		.sort((a, b) => comparePlaces(a.place, b.place) * (isOldest ? 1 : -1));
}

// A score stays a number with decimals, as the server tells it from others.
const encode = ([key, id]: Place) =>
	btoa(`[${JSON.stringify(key)}${Number.isInteger(key) ? ".0" : ""},${id}]`)
		.replaceAll("+", "-")
		.replaceAll("/", "_")
		.replace(/=+$/, "");

const decode = (cursor: string): Place =>
	JSON.parse(atob(cursor.replaceAll("-", "+").replaceAll("_", "/")));

/** What the reader and the lists' rows don't show is left out. */
export function itemRow({
	story: _story,
	score: _score,
	topics: _topics,
	feedback: _feedback,
	starred_at: _starred,
	picked_at: _picked,
	version: _version,
	...row
}: OfflineRow) {
	return row;
}

/** How many rows the view has: its articles, a story's counting once. */
export const countRows = (
	rows: readonly OfflineRow[],
	sources: readonly Source[],
	view: Pick<ListQuery, "view" | "id" | "unread">,
	now: number,
): number => {
	const articles = articlesOf(rows, sources, view, now);
	return isMark(view.view)
		? articles.length
		: new Set(articles.map(({ id, story }) => story ?? -id)).size;
};

/** The rows with the changes made on this device since the list was read, as
    the server would make them (items/state.py) or has. */
export function withChanges(
	rows: readonly OfflineRow[],
	changes: readonly KeptChange[],
): OfflineRow[] {
	const changed = new Map(rows.map((row) => [row.id, row]));
	// Read through another article of their story, here: unread with it.
	const through = new Map<number, number>();
	const set = (row: OfflineRow, patch: Partial<OfflineRow>) =>
		changed.set(row.id, { ...row, ...patch });
	const storyOf = ({ id, story }: OfflineRow) =>
		story === null
			? []
			: [...changed.values()].filter(
					(other) => other.story === story && other.id !== id,
				);
	for (const { item_id, at, state, answer } of changes) {
		const row = changed.get(item_id);
		if (!row || answer === null) continue;
		const given = answer ?? state;
		if (!given) continue;
		const time = `${new Date(at).toISOString().slice(0, 19)}Z`;
		const isRead =
			given.read ?? (state?.feedback === -1 && !row.read ? true : row.read);
		const starred = given.starred ?? row.starred;
		const picked = given.picked ?? row.picked;
		set(row, {
			read: isRead,
			starred,
			picked,
			feedback: given.feedback === undefined ? row.feedback : given.feedback,
			starred_at: starred ? (row.starred_at ?? time) : null,
			picked_at: picked ? (row.picked_at ?? time) : null,
		});
		if (answer) {
			for (const id of answer.story_changed ?? []) {
				const other = changed.get(id);
				if (other) set(other, { read: answer.read });
			}
		} else if (isRead && !row.read && state?.read_via !== "bulk") {
			for (const other of storyOf(row)) {
				if (other.read) continue;
				set(other, { read: true });
				through.set(other.id, item_id);
			}
		} else if (!isRead && row.read) {
			for (const other of storyOf(row))
				if (through.get(other.id) === item_id) set(other, { read: false });
		}
	}
	return [...changed.values()];
}

/** A page of a view. `isWhole`: the device keeps all that the view holds, so
    that its last page is the view's; else null is returned past it, as the
    server alone has what follows. */
export function listPage(
	rows: readonly OfflineRow[],
	sources: readonly Source[],
	query: ListQuery,
	{ isWhole, now }: { isWhole: boolean; now: number },
): Omit<ItemPage, "newest"> | null {
	let all = listed(rows, sources, query, now);
	if (query.cursor) {
		const after = decode(query.cursor);
		const direction = query.order === "oldest" ? 1 : -1;
		all = all.filter(
			({ place }) => comparePlaces(place, after) * direction > 0,
		);
	}
	if (all.length === 0 && !isWhole) return null;
	const page = all.slice(0, PAGE_SIZE);
	const last = page.at(-1);
	return {
		items: page.map(({ row }) => itemRow(row)),
		next_cursor:
			// In the oldest first, what isn't kept comes before the first page.
			last && (all.length > PAGE_SIZE || (!isWhole && query.order !== "oldest"))
				? encode(last.place)
				: null,
	};
}

/** The articles around one in a view, whether or not the view lists it. */
export function neighborsOf(
	rows: readonly OfflineRow[],
	sources: readonly Source[],
	article: OfflineRow,
	query: ListQuery,
	now: number,
): Neighbors {
	const place = placeOf(article, query);
	// Not in Starred or Picked: no place among them.
	if (place[0] === "") return { previous: null, next: null };
	const all = listed(rows, sources, query, now);
	const direction = query.order === "oldest" ? 1 : -1;
	const beside = (found?: { row: OfflineRow }) =>
		found ? { id: found.row.id, title: found.row.title } : null;
	const side = (other: { place: Place }) =>
		comparePlaces(other.place, place) * direction;
	return {
		previous: beside(all.findLast((other) => side(other) < 0)),
		next: beside(all.find((other) => side(other) > 0)),
	};
}
