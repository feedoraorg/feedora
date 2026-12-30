// SPDX-License-Identifier: AGPL-3.0-only

import { type InfiniteData, QueryClient } from "@tanstack/react-query";
import { beforeEach, expect, test, vi } from "vitest";
import type { Item, ItemPage, ItemRow } from "../../lib/apiTypes";
import {
	itemKey,
	itemsKey,
	itemWith,
	loadOverChanges,
	pageWith,
	patchItem,
	showInRows,
} from "./items";
import {
	knownState,
	patchOf,
	readStateAgain,
	revertOf,
	showStoryChange,
} from "./state";

const api = vi.hoisted(() => vi.fn());
const pollStatus = vi.hoisted(() => vi.fn(async () => {}));
vi.mock("../../lib/api", async (actual) => ({
	...(await actual<typeof import("../../lib/api")>()),
	api,
}));
vi.mock("../../app/queryClient", () => ({ pollStatus }));
const { ApiError } = await import("../../lib/api");

beforeEach(() => {
	api.mockReset();
	pollStatus.mockClear();
});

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

/** A list with articles 1 to 3 loaded, in a client of its own. */
function loaded() {
	const queryClient = new QueryClient();
	const key = itemsKey(
		{ view: "stream" },
		{ unread: true, top: false, oldest: false },
	);
	queryClient.setQueryData<InfiniteData<ItemPage>>(key, {
		pages: [
			{ items: [row(1), row(2), row(3)], next_cursor: null, newest: null },
		],
		pageParams: [null],
	});
	const rows = () =>
		queryClient
			.getQueryData<InfiniteData<ItemPage>>(key)
			?.pages[0]?.items.map(({ read, starred }) => ({ read, starred }));
	return { queryClient, rows };
}

const kept = {
	id: 2,
	read: true,
	starred: true,
	picked: false,
	feedback: null,
	story: [{ id: 3, read: true }],
} as Item;

test("after a failed change, the article and its story show the server's state", async () => {
	const { queryClient, rows } = loaded();
	api.mockResolvedValue(kept);
	// Two failures, one read.
	await Promise.all([
		readStateAgain(queryClient, 2),
		readStateAgain(queryClient, 2),
	]);
	expect(api).toHaveBeenCalledOnce();
	expect(pollStatus).toHaveBeenCalledOnce();
	expect(rows()).toEqual([
		{ read: false, starred: false },
		{ read: true, starred: true },
		{ read: true, starred: false },
	]);
});

test("the state is read once the changes on their way have ended", async () => {
	const { queryClient, rows } = loaded();
	api.mockResolvedValue(kept);
	let answer = () => {};
	const change = queryClient
		.getMutationCache()
		.build(queryClient, {
			scope: { id: "item-state" },
			mutationFn: () =>
				new Promise<void>((resolve) => {
					answer = resolve;
				}),
		})
		.execute(undefined);
	const reading = readStateAgain(queryClient, 2);
	await new Promise((resolve) => setTimeout(resolve));
	expect(api).not.toHaveBeenCalled();
	answer();
	await Promise.all([change, reading]);
	expect(rows()?.[1]).toEqual({ read: true, starred: true });
});

test("the state is asked again until Feedora answers, and not once refused", async () => {
	vi.useFakeTimers();
	try {
		const { queryClient, rows } = loaded();
		api
			.mockRejectedValueOnce(new ApiError(0, "network_error", "offline"))
			.mockResolvedValueOnce(kept);
		const reading = readStateAgain(queryClient, 2);
		await vi.advanceTimersByTimeAsync(1_999);
		expect(api).toHaveBeenCalledOnce();
		await vi.advanceTimersByTimeAsync(1);
		await reading;
		expect(rows()?.[1]).toEqual({ read: true, starred: true });

		api.mockReset().mockRejectedValue(new ApiError(404, "not_found", "gone"));
		await readStateAgain(queryClient, 2);
		expect(api).toHaveBeenCalledOnce();
	} finally {
		vi.useRealTimers();
	}
});

test("a load takes over the changes made while it was under way", async () => {
	const queryClient = new QueryClient();
	let answer: (page: ItemPage) => void = () => {};
	const loading = loadOverChanges<ItemPage>(
		() => new Promise((resolve) => (answer = resolve)),
		pageWith,
		// One was on its way to the server already.
		new Map([[1, { read: true }]]),
	);
	patchItem(queryClient, 1, { starred: true });
	patchItem(queryClient, 2, { starred: true, feedback: 1 });
	patchItem(queryClient, 2, { starred: false });
	const loaded = [row(1), row(2, { starred: true }), row(3)];
	answer({ items: loaded, next_cursor: null, newest: null });
	const page = await loading;
	expect(page.items).toEqual([
		row(1, { read: true, starred: true }),
		row(2),
		row(3),
	]);

	// The next load starts anew: its answer knows them.
	const later = await loadOverChanges(
		async () => ({ items: loaded }),
		pageWith,
		new Map(),
	);
	expect(later.items).toEqual(loaded);
});

test("an article's load takes over the changes of its story too", async () => {
	const story = [{ id: 2, read: false }];
	const item = { id: 1, read: false, starred: true, story } as Item;
	expect(
		itemWith(
			item,
			new Map([
				[2, { read: true }],
				[1, { read: true }],
			]),
		),
	).toMatchObject({
		read: true,
		starred: true,
		story: [{ id: 2, read: true }],
	});
});

test("a loaded article's state shows in its row, and in its story's", () => {
	const queryClient = new QueryClient();
	const key = itemsKey(
		{ view: "stream" },
		{ unread: true, top: false, oldest: false },
	);
	queryClient.setQueryData<InfiniteData<ItemPage>>(key, {
		pages: [
			{ items: [row(1), row(2), row(3)], next_cursor: null, newest: null },
		],
		pageParams: [null],
	});
	const items = () =>
		queryClient.getQueryData<InfiniteData<ItemPage>>(key)?.pages[0]?.items;
	const before = items();
	const loaded = { id: 1, read: false, starred: false, picked: false };
	showInRows(queryClient, { ...loaded, story: [] } as unknown as Item);
	// Nothing new: the same rows.
	expect(items()).toBe(before);
	showInRows(queryClient, {
		...loaded,
		starred: true,
		story: [{ id: 3, read: true }],
	} as Item);
	expect(items()).toEqual([
		row(1, { starred: true }),
		row(2),
		row(3, { read: true }),
	]);
	expect(items()?.[1]).toBe(before?.[1]);
});
