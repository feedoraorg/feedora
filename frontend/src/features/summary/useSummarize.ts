import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import type { ArticleSummary, Item } from "../../lib/apiTypes";
import { type StreamRun, useChatStream } from "../../lib/useChatStream";
import { itemKey } from "../list/items";

export type SummaryRun = StreamRun;

/** Summarize, or Regenerate: streams the article's summary and puts the
    stored one in the article once it ends. Pressed again while it streams,
    it does nothing. Leaving the article stops it, and the server keeps
    nothing. `hasStarted` once it ran here: the card then keeps the room a
    summary takes. */
export function useSummarize(id: number) {
	const queryClient = useQueryClient();
	const stream = useChatStream();
	const [hasStarted, setStarted] = useState(false);
	const { start: startStream } = stream;

	const start = useCallback(() => {
		setStarted(true);
		startStream(`/api/items/${id}/summary`, {
			onDone: (data) => {
				const { summary } = data as { summary: ArticleSummary };
				queryClient.setQueryData<Item>(
					itemKey(id),
					(item) => item && { ...item, summary },
				);
			},
		});
	}, [id, queryClient, startStream]);

	return { run: stream.run, start, hasStarted };
}
