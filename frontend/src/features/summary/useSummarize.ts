import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import type {
	ArticleSummary,
	DiscussionSummary,
	Item,
} from "../../lib/apiTypes";
import { type StreamRun, useChatStream } from "../../lib/useChatStream";
import { itemKey } from "../list/items";

export type SummaryRun = StreamRun;

/** What a summary is of: the article's text, or its HN discussion. */
export type SummaryKind = "article" | "discussion";

/** Summarize, or Regenerate: streams the article's summary, or its
    discussion's (`kind`), and puts the stored one in the article once it
    ends. Pressed again while it streams, it does nothing. Leaving the
    article stops it, and the server keeps nothing. `hasStarted` once it ran
    here: the card then keeps the room a summary takes. */
export function useSummarize(id: number, kind: SummaryKind = "article") {
	const queryClient = useQueryClient();
	const stream = useChatStream();
	const [hasStarted, setStarted] = useState(false);
	const { start: startStream } = stream;

	const start = useCallback(() => {
		setStarted(true);
		const path = kind === "article" ? "summary" : "discussion-summary";
		startStream(`/api/items/${id}/${path}`, {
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
	}, [id, kind, queryClient, startStream]);

	return { run: stream.run, start, hasStarted };
}
