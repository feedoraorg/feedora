// SPDX-License-Identifier: AGPL-3.0-only

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { api, retryServerErrors } from "../../lib/api";
import type { Item } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { sendReadingTime, startReadingTimer } from "../../lib/readingTimer";
import { isChangingHighlights } from "../highlights/pending";
import {
	itemKey,
	itemWith,
	loadOverChanges,
	patchItems,
	showInRows,
} from "../list/items";
import { changesNow, useChangeState } from "../list/state";
import { isFeedoraAway } from "../offline/reach";

// How often the open article is asked again while its text is still to be
// extracted, so that the text shows once it is, without reopening it.
const PENDING_TEXT_POLL_MS = 5_000;

/** The article, as the reader shows it; not asked while `enabled` is false.
    `staleTime`: how long a loaded one is kept without asking again.
    `untilExtracted`: asked again while its text is still to be extracted
    (only while the tab is in view). */
export function useItem(
	id: number,
	{ enabled = true, staleTime = 0, untilExtracted = false } = {},
) {
	const queryClient = useQueryClient();
	return useQuery({
		enabled,
		staleTime,
		queryKey: itemKey(id),
		queryFn: async ({ signal }) => {
			// While a change of its highlights is on its way, the copy shown
			// stays: an answer loaded now may predate it and undo it.
			const shown = queryClient.getQueryData<Item>(itemKey(id));
			if (shown && isChangingHighlights(id)) return shown;
			const item = await loadOverChanges(
				() =>
					api("get", "/api/items/{item_id}", {
						signal,
						path: { item_id: id },
					}),
				itemWith,
				changesNow(queryClient),
			);
			showInRows(queryClient, item);
			return item;
		},
		retry: retryServerErrors,
		refetchOnWindowFocus: false,
		// Not after a failed load: an article merged into another one meanwhile
		// is gone for good.
		refetchInterval: (query) =>
			untilExtracted &&
			query.state.status === "success" &&
			query.state.data?.content_from === null &&
			!query.state.data.text_removed
				? PENDING_TEXT_POLL_MS
				: false,
	});
}

/** Marks the article read once it is open, at once in every list. Decided
    once: at once for a copy that is unread, else, while `isLoading`, by the
    load, since the copy may be older than a Mark as unread on another device.
    Mark as unread, pressed meanwhile or later, keeps it unread. */
export function useMarkReadOnOpen(item: Item | undefined, isLoading: boolean) {
	const changeState = useChangeState();
	const queryClient = useQueryClient();
	const decided = useRef(false);
	const waited = useRef(false);
	useEffect(() => {
		if (!item || decided.current) return;
		if (item.read && isLoading) {
			waited.current = true;
			return;
		}
		decided.current = true;
		// Read as it opened and unread before the load ended: pressed here.
		if (item.read || (waited.current && isLoading)) return;
		changeState(
			item.id,
			{ read: true, read_via: "open" },
			{ failed: t("reader.markReadFailed") },
		);
		// The server reads its whole story: the other articles' rows too, and
		// their entries in this article's story.
		const unread = item.story.filter((member) => !member.read);
		if (unread.length > 0) {
			patchItems(
				queryClient,
				unread.map((member) => member.id),
				{ read: true },
			);
			queryClient.setQueryData<Item>(itemKey(item.id), (cached) =>
				cached
					? {
							...cached,
							story: cached.story.map((member) => ({
								...member,
								read: true,
							})),
						}
					: cached,
			);
		}
	}, [item, isLoading, changeState, queryClient]);
}

/** Records the active reading time while the article is open. */
export function useReadingTime(item: Item | undefined) {
	const id = item?.id;
	const firstSeen = item?.first_seen_at;
	useEffect(() => {
		if (id === undefined) return;
		return startReadingTimer(document, (seconds) => {
			if (firstSeen && isFeedoraAway())
				void import("../offline/changes")
					.then(({ keepChanges }) =>
						keepChanges([{ id, first_seen_at: firstSeen }], {
							reading_seconds: seconds,
						}),
					)
					.catch(() => {});
			else sendReadingTime(id, seconds);
		});
	}, [id, firstSeen]);
}
