// SPDX-License-Identifier: AGPL-3.0-only

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { api, retryServerErrors } from "../../lib/api";
import type { Item } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { sendReadingTime, startReadingTimer } from "../../lib/readingTimer";
import { isChangingHighlights } from "../highlights/pending";
import { itemKey, patchItems } from "../list/items";
import { isChangingState, useChangeState } from "../list/state";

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
		queryFn: ({ signal }) => {
			// While a change of its state is on its way, the copy shown stays:
			// an answer loaded now may predate the change and undo it.
			const shown = queryClient.getQueryData<Item>(itemKey(id));
			if (
				shown &&
				(isChangingState(queryClient, id) || isChangingHighlights(id))
			)
				return shown;
			return api("get", "/api/items/{item_id}", {
				signal,
				path: { item_id: id },
			});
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
    once, as it first loads: Mark as unread then keeps it unread. */
export function useMarkReadOnOpen(item: Item | undefined) {
	const changeState = useChangeState();
	const queryClient = useQueryClient();
	const decided = useRef(false);
	useEffect(() => {
		if (!item || decided.current) return;
		decided.current = true;
		if (item.read) return;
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
	}, [item, changeState, queryClient]);
}

/** Records the active reading time while the article is open. */
export function useReadingTime(item: Item | undefined) {
	const id = item?.id;
	useEffect(() => {
		if (id === undefined) return;
		return startReadingTimer(document, (seconds) =>
			sendReadingTime(id, seconds),
		);
	}, [id]);
}
