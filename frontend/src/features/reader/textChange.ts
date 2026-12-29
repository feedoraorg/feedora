// SPDX-License-Identifier: AGPL-3.0-only

import {
	type InfiniteData,
	useMutation,
	useQueryClient,
} from "@tanstack/react-query";
import { useCallback } from "react";
import { api } from "../../lib/api";
import type { Item, ItemPage } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { showToast } from "../../ui/toasts";
import { ITEMS_KEY, itemKey } from "../list/items";
import { isNetworkError } from "../status/status";
import { summarySizeKey } from "../summary/summary";

export type TextChange = "refetch" | "useFeedText";

const ROUTES = {
	refetch: "/api/items/{item_id}/refetch",
	useFeedText: "/api/items/{item_id}/use-feed-text",
} as const;

/** The ⋯ menu's text changes that the article offers: Use feed text when the
    feed carries a text the reader doesn't show yet, Re-fetch article when it
    has a web page other than the Hacker News post it shows. */
export function textChanges(
	item: Pick<Item, "has_feed_text" | "content_from" | "hacker_news">,
	isWeb: boolean,
): TextChange[] {
	const changes: TextChange[] = [];
	const showsFeedText =
		item.content_from === "feed" || item.content_from === "fallback";
	if (item.has_feed_text && !showsFeedText) changes.push("useFeedText");
	const post = item.hacker_news;
	const isOwnPage = post?.text === "post" && !post.link;
	if (isWeb && !isOwnPage) changes.push("refetch");
	return changes;
}

/** The article with its new text, keeping the state as loaded: a state
    change made meanwhile is the newer one. */
export function withNewText(loaded: Item | undefined, changed: Item): Item {
	return loaded
		? {
				...changed,
				read: loaded.read,
				starred: loaded.starred,
				picked: loaded.picked,
				feedback: loaded.feedback,
			}
		: changed;
}

/** Replaces the article's text: the reader shows the new one when it comes,
    and a toast says so when it doesn't, the old text staying. `onChanged`
    follows a text that came; `refetchFailed` is what a page without a text
    is said to be, under a button of another name. */
export function useTextChange({
	onChanged,
	refetchFailed = "reader.refetchFailed",
}: {
	onChanged?: () => void;
	refetchFailed?: "reader.refetchFailed" | "reader.hackerNews.unreadable";
} = {}) {
	const queryClient = useQueryClient();
	const { mutate, isPending } = useMutation({
		mutationFn: ({ id, change }: { id: number; change: TextChange }) =>
			api("post", ROUTES[change], { path: { item_id: id } }),
		onSuccess: (changed) => {
			queryClient.setQueryData<Item>(itemKey(changed.id), (loaded) =>
				withNewText(loaded, changed),
			);
			// A row's "Title only" or "PDF" label: the article has a text now.
			queryClient.setQueriesData<InfiniteData<ItemPage>>(
				{ queryKey: ITEMS_KEY },
				(data) =>
					data && {
						...data,
						pages: data.pages.map((page) => ({
							...page,
							items: page.items.map((row) =>
								row.id === changed.id ? { ...row, label: null } : row,
							),
						})),
					},
			);
			// What a summary of it would cost follows the text.
			void queryClient.invalidateQueries({
				queryKey: summarySizeKey(changed.id),
			});
			onChanged?.();
		},
		onError: (error, { change }) => {
			if (isNetworkError(error)) return;
			showToast(
				t(change === "refetch" ? refetchFailed : "reader.feedTextFailed"),
			);
		},
	});
	const change = useCallback(
		(id: number, change: TextChange) => mutate({ id, change }),
		[mutate],
	);
	return { change, isPending };
}
