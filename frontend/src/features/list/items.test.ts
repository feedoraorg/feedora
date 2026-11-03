import { QueryClient } from "@tanstack/react-query";
import { expect, test } from "vitest";
import type { Status } from "../../lib/apiTypes";
import { isLoadedList, itemsKey, newCount } from "./items";

test("only a list with rows is a loaded list", () => {
	const queryClient = new QueryClient();
	const cache = queryClient.getQueryCache();
	const loaded = itemsKey({ view: "stream" }, true);
	queryClient.setQueryData(loaded, { pages: [], pageParams: [] });
	queryClient.setQueryData(["sources"], []);
	const loading = cache.build(queryClient, {
		queryKey: itemsKey({ view: "starred" }, false),
	});
	const loadedLists = cache.getAll().filter(isLoadedList);
	expect(loadedLists.map((query) => query.queryKey)).toEqual([loaded]);
	expect(isLoadedList(loading)).toBe(false);
});

test("counts the new articles of the shown view", () => {
	const status = {
		new: { stream: 5, sources: [{ id: 2, count: 3 }] },
	} as Status;
	expect(newCount({ view: "stream" }, status)).toBe(5);
	expect(newCount({ view: "source", id: 2 }, status)).toBe(3);
	expect(newCount({ view: "source", id: 7 }, status)).toBe(0);
	expect(newCount({ view: "starred" }, status)).toBe(0);
	expect(newCount({ view: "stream" }, { ...status, new: null })).toBe(0);
	expect(newCount({ view: "stream" })).toBe(0);
});
