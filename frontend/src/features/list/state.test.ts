// SPDX-License-Identifier: AGPL-3.0-only

import { type InfiniteData, QueryClient } from "@tanstack/react-query";
import { expect, test } from "vitest";
import type { Item, ItemPage, ItemRow } from "../../lib/apiTypes";
import { itemKey, itemsKey } from "./items";
import { knownState, patchOf, revertOf, showStoryChange } from "./state";

test("a change shows as the fields it sets", () => {
	expect(patchOf({ starred: true })).toEqual({ starred: true });
	expect(patchOf({ read: true, read_via: "open" })).toEqual({ read: true });
	expect(patchOf({ feedback: null })).toEqual({ feedback: null });
	expect(patchOf({ feedback: 1 }, { read: false })).toEqual({ feedback: 1 });
});

test("👎 on an unread article also marks it read", () => {
	expect(patchOf({ feedback: -1 }, { read: false })).toEqual({
		feedback: -1,
		read: true,
	});
	expect(patchOf({ feedback: -1 }, { read: true })).toEqual({ feedback: -1 });
	// Unknown state: the server decides, and the next load shows it.
	expect(patchOf({ feedback: -1 })).toEqual({ feedback: -1 });
	expect(patchOf({ feedback: -1, read: false }, { read: false })).toEqual({
		feedback: -1,
		read: false,
	});
});

test("a failed change reverts only what nothing changed since", () => {
	const before = { read: false, starred: false, feedback: null };
	const patch = { feedback: -1, read: true } as const;
	expect(revertOf(patch, before, { ...before, ...patch })).toEqual({
		feedback: null,
		read: false,
	});
	// Marked unread again in the meantime: only the feedback goes back.
	expect(
		revertOf(patch, before, { read: false, starred: false, feedback: -1 }),
	).toEqual({ feedback: null });
	// A row doesn't know the feedback, so there is nothing to put back.
	expect(revertOf({ feedback: 1 }, { read: true }, { read: true })).toEqual({});
	expect(revertOf({ starred: true }, undefined, undefined)).toEqual({});
});

function row(id: number, fields: Partial<ItemRow> = {}): ItemRow {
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
		...fields,
	};
}

test("the known state comes from the reader, else from a list", () => {
	const queryClient = new QueryClient();
	queryClient.setQueryData<InfiniteData<ItemPage>>(
		itemsKey({ view: "stream" }, { unread: true, top: false, oldest: false }),
		{
			pages: [
				{
					items: [row(1), row(2, { starred: true })],
					next_cursor: null,
					newest: null,
				},
			],
			pageParams: [null],
		},
	);
	expect(knownState(queryClient, 2)).toEqual({
		read: false,
		starred: true,
		picked: false,
	});
	queryClient.setQueryData(itemKey(2), {
		id: 2,
		read: true,
		starred: true,
		picked: true,
		feedback: 1,
	} as Item);
	expect(knownState(queryClient, 2)).toEqual({
		read: true,
		starred: true,
		picked: true,
		feedback: 1,
	});
	expect(knownState(queryClient, 3)).toBeUndefined();
});

test("a story read or unread with an article shows in its rows and card", () => {
	const queryClient = new QueryClient();
	const key = itemsKey(
		{ view: "starred" },
		{ unread: false, top: false, oldest: false },
	);
	queryClient.setQueryData<InfiniteData<ItemPage>>(key, {
		pages: [
			{ items: [row(1), row(2), row(3)], next_cursor: null, newest: null },
		],
		pageParams: [null],
	});
	queryClient.setQueryData(itemKey(1), {
		id: 1,
		read: true,
		story: [
			{ id: 2, read: false },
			{ id: 4, read: false },
		],
	} as Item);
	const state = { read: true, starred: false, picked: false, feedback: null };
	showStoryChange(queryClient, 1, { ...state, story_changed: [2, 4] });
	const page = queryClient.getQueryData<InfiniteData<ItemPage>>(key)?.pages[0];
	expect(page?.items.map((i) => i.read)).toEqual([false, true, false]);
	expect(
		queryClient.getQueryData<Item>(itemKey(1))?.story.map((m) => m.read),
	).toEqual([true, true]);
	// Nothing changed: nothing patched.
	showStoryChange(queryClient, 1, { ...state, read: false });
	expect(
		queryClient.getQueryData<Item>(itemKey(1))?.story.map((m) => m.read),
	).toEqual([true, true]);
});
