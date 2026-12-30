// SPDX-License-Identifier: AGPL-3.0-only

import { type InfiniteData, QueryClient } from "@tanstack/react-query";
import { expect, test } from "vitest";
import type { Item, ItemPage, ItemRow, Status } from "../../lib/apiTypes";
import {
	isLoadedList,
	itemKey,
	itemsKey,
	markAllCount,
	markedPages,
	newCount,
	patchItem,
	patchItems,
	stepTo,
	withoutRepeats,
} from "./items";

test("only a list with rows is a loaded list", () => {
	const queryClient = new QueryClient();
	const cache = queryClient.getQueryCache();
	const loaded = itemsKey(
		{ view: "stream" },
		{ unread: true, top: false, oldest: false },
	);
	queryClient.setQueryData(loaded, { pages: [], pageParams: [] });
	queryClient.setQueryData(["sources"], []);
	const loading = cache.build(queryClient, {
		queryKey: itemsKey(
			{ view: "starred" },
			{ unread: false, top: false, oldest: false },
		),
	});
	const loadedLists = cache.getAll().filter(isLoadedList);
	expect(loadedLists.map((query) => query.queryKey)).toEqual([loaded]);
	expect(isLoadedList(loading)).toBe(false);
});

test("counts the new articles of the shown view", () => {
	const status = {
		new: {
			stream: 5,
			sources: [{ id: 2, count: 3 }],
			saved: [{ id: 2, count: 1 }],
			topics: [{ id: 2, count: 4 }],
		},
	} as Status;
	expect(newCount({ view: "stream" }, status)).toBe(5);
	expect(newCount({ view: "source", id: 2 }, status)).toBe(3);
	expect(newCount({ view: "source", id: 7 }, status)).toBe(0);
	expect(newCount({ view: "saved", id: 2 }, status)).toBe(1);
	expect(newCount({ view: "saved", id: 7 }, status)).toBe(0);
	expect(newCount({ view: "topic", id: 2 }, status)).toBe(4);
	expect(newCount({ view: "topic", id: 7 }, status)).toBe(0);
	expect(newCount({ view: "starred" }, status)).toBe(0);
	expect(newCount({ view: "stream" }, { ...status, new: null })).toBe(0);
	expect(newCount({ view: "stream" })).toBe(0);
});

function row(id: number): ItemRow {
	return {
		id,
		title: `Article ${id}`,
		url: `https://feedora.example.com/${id}`,
		sources: [],
		published_at: null,
		first_seen_at: "2026-11-03T10:00:00Z",
		listed_at: "2026-11-03T10:00:00Z",
		read: false,
		starred: false,
		picked: false,
		label: null,
		story_others: 0,
		picture: null,
	};
}

function pages(...ids: number[][]): InfiniteData<ItemPage> {
	return {
		pages: ids.map((page) => ({
			items: page.map(row),
			next_cursor: null,
			newest: null,
		})),
		pageParams: ids.map(() => null),
	};
}

test("patches an article in every loaded list, in place", () => {
	const queryClient = new QueryClient();
	const unread = itemsKey(
		{ view: "stream" },
		{ unread: true, top: false, oldest: false },
	);
	const source = itemsKey(
		{ view: "source", id: 1 },
		{ unread: false, top: false, oldest: false },
	);
	const other = itemsKey(
		{ view: "starred" },
		{ unread: false, top: false, oldest: false },
	);
	queryClient.setQueryData(unread, pages([1, 2], [3]));
	queryClient.setQueryData(source, pages([3, 4]));
	queryClient.setQueryData(other, pages([5]));
	const before = {
		unread: queryClient.getQueryData<InfiniteData<ItemPage>>(unread),
		other: queryClient.getQueryData(other),
	};

	patchItem(queryClient, 3, { read: true });

	const after = queryClient.getQueryData<InfiniteData<ItemPage>>(unread);
	expect(
		after?.pages.flatMap((p) => p.items.map((i) => [i.id, i.read])),
	).toEqual([
		[1, false],
		[2, false],
		[3, true],
	]);
	// Untouched pages, rows and lists keep their objects.
	expect(after?.pages[0]).toBe(before.unread?.pages[0]);
	expect(queryClient.getQueryData(other)).toBe(before.other);
	const patched = queryClient.getQueryData<InfiniteData<ItemPage>>(source);
	expect(patched?.pages[0]?.items.map((i) => i.read)).toEqual([true, false]);
});

test("patches the article the reader shows", () => {
	const queryClient = new QueryClient();
	queryClient.setQueryData(itemKey(3), { id: 3, read: false } as Item);
	patchItem(queryClient, 3, { read: true, starred: true });
	expect(queryClient.getQueryData(itemKey(3))).toEqual({
		id: 3,
		read: true,
		starred: true,
	});
	patchItem(queryClient, 4, { read: true });
	expect(queryClient.getQueryData(itemKey(4))).toBeUndefined();
});

test("patches several articles at once", () => {
	const queryClient = new QueryClient();
	const unread = itemsKey(
		{ view: "stream" },
		{ unread: true, top: false, oldest: false },
	);
	queryClient.setQueryData(unread, pages([1, 2], [3]));
	const before = queryClient.getQueryData<InfiniteData<ItemPage>>(unread);
	patchItems(queryClient, [1, 3], { read: true });
	const after = queryClient.getQueryData<InfiniteData<ItemPage>>(unread);
	expect(
		after?.pages.flatMap((p) => p.items.map((i) => [i.id, i.read])),
	).toEqual([
		[1, true],
		[2, false],
		[3, true],
	]);
	expect(after?.pages[0]?.items[1]).toBe(before?.pages[0]?.items[1]);
});

test("Mark all as read counts the view's unread articles listed", () => {
	const status = {
		unread: {
			stream: 12,
			today: 7,
			sources: [{ id: 2, count: 4 }],
			saved: [{ id: 2, count: 6 }],
			topics: [{ id: 3, count: 5 }],
		},
		new: {
			stream: 3,
			today: 2,
			sources: [{ id: 2, count: 1 }],
			saved: [{ id: 9, count: 1 }],
			topics: [{ id: 3, count: 2 }],
		},
	} as Status;
	expect(markAllCount({ view: "stream" }, status)).toBe(9);
	expect(markAllCount({ view: "today" }, status)).toBe(5);
	expect(markAllCount({ view: "source", id: 2 }, status)).toBe(3);
	expect(markAllCount({ view: "source", id: 5 }, status)).toBe(0);
	expect(markAllCount({ view: "saved", id: 2 }, status)).toBe(6);
	expect(markAllCount({ view: "topic", id: 3 }, status)).toBe(3);
	expect(markAllCount({ view: "starred" }, status)).toBe(0);
	expect(markAllCount({ view: "stream" })).toBe(0);
	// Once counted, only the new ones still unread are left out.
	const left = (new_unread: number) =>
		markAllCount({ view: "stream" }, { ...status, new_unread });
	expect([left(3), left(1), left(0)]).toEqual([9, 11, 12]);
});

test("j and k open the next and previous article, else the first", () => {
	expect(stepTo([4, 7, 9], 7, 1)).toBe(9);
	expect(stepTo([4, 7, 9], 7, -1)).toBe(4);
	// At either end nothing opens.
	expect(stepTo([4, 7, 9], 9, 1)).toBeNull();
	expect(stepTo([4, 7, 9], 4, -1)).toBeNull();
	// None open, or one that isn't in the list, such as from a link.
	expect(stepTo([4, 7, 9], null, 1)).toBe(4);
	expect(stepTo([4, 7, 9], null, -1)).toBe(4);
	expect(stepTo([4, 7, 9], 5, 1)).toBe(4);
	expect(stepTo([], null, 1)).toBeNull();
});

test("Starred drops unstarred rows, the open article's on request", () => {
	const rows = (...ids: [number, boolean][]) => ({
		items: ids.map(([id, starred]) => ({ id, starred, picked: false })),
	});
	const pages = [rows([1, true], [2, false]), rows([3, true], [4, false])];
	const ids = (open: number | null) =>
		markedPages(pages, open, "starred").map((page) =>
			page.items.map((i) => i.id),
		);
	expect(ids(null)).toEqual([[1], [3]]);
	// Kept for Previous and Next until the reader moves on.
	expect(ids(2)).toEqual([[1, 2], [3]]);
	// Pages with nothing to drop keep their objects.
	const some = [rows([1, true]), rows([2, false])];
	expect(markedPages(some, 2, "starred")).toBe(some);
	expect(markedPages(some, null, "starred")[0]).toBe(some[0]);
});

test("an article two pages have shows once, at its first place", () => {
	const page = (...ids: number[]): ItemPage => ({
		items: ids.map(row),
		next_cursor: null,
		newest: "n",
	});
	const pages = [page(1, 2), page(3, 1), page(4)];
	const shown = withoutRepeats({ pages, pageParams: [] }).pages;
	expect(shown.map((p) => p.items.map((i) => i.id))).toEqual([
		[1, 2],
		[3],
		[4],
	]);
	// Pages with nothing to drop keep their objects.
	expect(shown[0]).toBe(pages[0]);
});

test("Picked drops unpicked rows", () => {
	const pages = [
		{
			items: [
				{ id: 1, starred: false, picked: true },
				{ id: 2, starred: true, picked: false },
			],
		},
	];
	const ids = (open: number | null) =>
		markedPages(pages, open, "picked").map((page) =>
			page.items.map((i) => i.id),
		);
	expect(ids(null)).toEqual([[1]]);
	expect(ids(2)).toEqual([[1, 2]]);
});
