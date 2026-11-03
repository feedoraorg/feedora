import { QueryClient } from "@tanstack/react-query";
import { expect, test } from "vitest";
import { isLoadedList, itemsKey } from "./items";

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
