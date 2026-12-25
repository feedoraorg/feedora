import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../lib/api";
import type { FeedList, ListFeed } from "../../lib/apiTypes";

export const LIST_FEEDS_KEY = ["list-feeds"] as const;

/** The published feeds of lists: Starred's first, then by name. */
export function useListFeeds() {
	return useQuery({
		queryKey: LIST_FEEDS_KEY,
		queryFn: ({ signal }) => api("get", "/api/list-feeds", { signal }),
	});
}

/** The feed of `list`, among the published ones. */
export function feedOf(
	feeds: ListFeed[] | undefined,
	list: FeedList,
): ListFeed | undefined {
	return feeds?.find(
		(feed) => feed.view === list.view && feed.list_id === (list.id ?? null),
	);
}

/** The address to give a feed reader. The server gives it relative unless
    FEEDORA_PUBLIC_URL is set: TLS ends at the reverse proxy, out of its
    sight, while the browser knows the scheme and host it uses. */
export function feedAddress(url: string, origin = location.origin): string {
	return new URL(url, origin).href;
}

/** Publish a list, give its feed a new address, or turn it off; each then
    reads the feeds again. */
export function useListFeedChanges() {
	const queryClient = useQueryClient();
	const onSettled = () =>
		queryClient.invalidateQueries({ queryKey: LIST_FEEDS_KEY });
	return {
		publish: useMutation({
			networkMode: "online",
			mutationFn: (list: FeedList) =>
				api("post", "/api/list-feeds", { body: list }),
			onSettled,
		}),
		newAddress: useMutation({
			networkMode: "online",
			mutationFn: (id: number) =>
				api("post", "/api/list-feeds/{list_feed_id}/address", {
					path: { list_feed_id: id },
				}),
			onSettled,
		}),
		turnOff: useMutation({
			networkMode: "online",
			mutationFn: (id: number) =>
				api("delete", "/api/list-feeds/{list_feed_id}", {
					path: { list_feed_id: id },
				}),
			onSettled,
		}),
	};
}
