import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { onRequestError } from "../../app/queryClient";
import { ApiError } from "../../lib/api";
import type { ArticleSummary, Item } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { postStream, streamError } from "../../lib/stream";
import { itemKey } from "../list/items";

/** A summary being written, or one that failed. */
export type SummaryRun =
	| { status: "streaming"; text: string }
	| { status: "failed"; error: ApiError };

/** Summarize, or Regenerate: streams the article's summary, shown at most
    once per frame, and puts the stored one in the article once it ends.
    Pressed again while it streams, it does nothing. Leaving the article
    stops it, and the server keeps nothing. `hasStarted` once it ran here:
    the card then keeps the room a summary takes. */
export function useSummarize(id: number) {
	const queryClient = useQueryClient();
	const [run, setRun] = useState<SummaryRun | null>(null);
	const [hasStarted, setStarted] = useState(false);
	const isStreaming = useRef(false);
	const current = useRef<AbortController | null>(null);
	useEffect(() => () => current.current?.abort(), []);

	const start = useCallback(() => {
		if (isStreaming.current) return;
		isStreaming.current = true;
		setStarted(true);
		const controller = new AbortController();
		current.current = controller;
		let text = "";
		let frame = 0;
		let failed: ApiError | null = null;
		let isDone = false;
		setRun({ status: "streaming", text });
		const show = () => {
			frame = 0;
			setRun({ status: "streaming", text });
		};
		postStream(
			`/api/items/${id}/summary`,
			({ event, data }) => {
				if (event === "delta") {
					text += (data as { text: string }).text;
					frame ||= requestAnimationFrame(show);
				} else if (event === "done") {
					isDone = true;
					const { summary } = data as { summary: ArticleSummary };
					queryClient.setQueryData<Item>(
						itemKey(id),
						(item) => item && { ...item, summary },
					);
				} else if (event === "error") {
					failed = streamError(data);
				}
			},
			controller.signal,
		)
			.then(
				() => {
					// The connection ended before the summary did.
					if (!isDone) failed ??= streamError({ code: "network_error" });
				},
				(error) => {
					// Stored already: only the end of the connection was lost.
					if (isDone) return;
					failed =
						error instanceof ApiError
							? error
							: new ApiError(0, "unknown", t("error.unknown"));
				},
			)
			.finally(() => {
				cancelAnimationFrame(frame);
				if (controller.signal.aborted) return;
				isStreaming.current = false;
				setRun(failed ? { status: "failed", error: failed } : null);
				if (failed) onRequestError(failed);
			});
	}, [id, queryClient]);

	return { run, start, hasStarted };
}
