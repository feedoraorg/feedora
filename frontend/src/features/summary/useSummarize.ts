// SPDX-License-Identifier: AGPL-3.0-only

import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import type {
	ArticleSummary,
	DiscussionSummary,
	Item,
} from "../../lib/apiTypes";
import {
	type StreamRun,
	useChatStream,
	useLostAnswer,
} from "../../lib/useChatStream";
import { itemKey } from "../list/items";

export type SummaryRun = StreamRun;

/** A call big enough to ask first: its prompt's tokens, and their cost in
    USD at the input price, null when the model has none. */
export type SummarySize = { tokens: number; cost: number | null };

/** What a summary is of: the article's text, or its HN discussion. */
export type SummaryKind = "article" | "discussion";

/** Summarize, or Regenerate: streams the article's summary, or its
    discussion's (`kind`), and puts the stored one in the article once it
    ends. Pressed again while it streams, it does nothing. Leaving the
    article stops it, and the server keeps nothing. `hasStarted` once it ran
    here: the card then keeps the room a summary takes. A call big enough
    asks first: `asking` holds its size until `confirm` runs it or
    `cancel` drops it. `item` is the article as loaded. */
export function useSummarize(
	item: Item | undefined,
	id: number,
	kind: SummaryKind = "article",
) {
	const queryClient = useQueryClient();
	const stream = useChatStream();
	const [hasStarted, setStarted] = useState(false);
	const [asking, setAsking] = useState<SummarySize | null>(null);
	const { start: startStream } = stream;
	const stored = kind === "article" ? item?.summary : item?.discussion_summary;
	useLostAnswer(
		stream.run,
		stored?.created_at,
		() => void queryClient.invalidateQueries({ queryKey: itemKey(id) }),
		stream.clear,
	);

	const run = useCallback(
		(confirmed: boolean) => {
			setStarted(true);
			setAsking(null);
			const path = kind === "article" ? "summary" : "discussion-summary";
			startStream(`/api/items/${id}/${path}`, {
				body: confirmed ? { confirmed } : undefined,
				onConfirm: (data) => setAsking(data as SummarySize),
				onDone: (data) => {
					// The server answers with the summary of the kind asked.
					const { summary } = data as {
						summary: ArticleSummary | DiscussionSummary;
					};
					queryClient.setQueryData<Item>(
						itemKey(id),
						(item) =>
							item &&
							(kind === "article"
								? { ...item, summary: summary as ArticleSummary }
								: {
										...item,
										discussion_summary: summary as DiscussionSummary,
									}),
					);
				},
			});
		},
		[id, kind, queryClient, startStream],
	);
	const start = useCallback(() => run(false), [run]);
	const confirm = useCallback(() => run(true), [run]);
	const cancel = useCallback(() => {
		setAsking(null);
		setStarted(false);
	}, []);

	return { run: stream.run, start, hasStarted, asking, confirm, cancel };
}
