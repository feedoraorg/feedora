import { useCallback, useEffect, useRef, useState } from "react";
import { onRequestError } from "../app/queryClient";
import { ApiError } from "./api";
import { t } from "./i18n";
import { postStream, streamError } from "./stream";

/** An answer being written, or one that failed. `step` is what the server
    said it is doing before the model writes, such as `fetching` a
    discussion's comments. */
export type StreamRun =
	| { status: "streaming"; text: string; step?: string }
	| { status: "failed"; error: ApiError };

/** How a stream ended: `text` is what it wrote. */
export type StreamEnd = {
	status: "done" | "stopped" | "failed";
	text: string;
};

type Options = {
	body?: unknown;
	/** The `done` event's data. */
	onDone: (data: unknown) => void;
	/** The `confirm` event's data: the call asks first, and ends without
	    one (a big discussion summary). */
	onConfirm?: (data: unknown) => void;
	onEnd?: (end: StreamEnd) => void;
};

/** A streamed AI answer, summary or chat (architecture §11.5): its text is
    shown at most once per frame. `start` does nothing while one streams;
    `stop`, or leaving the component, aborts it. A failure stays shown in
    `run` until the next start, and goes to the app's error handling too
    (sign-in, connection banner). */
export function useChatStream() {
	const [run, setRun] = useState<StreamRun | null>(null);
	const current = useRef<AbortController | null>(null);
	const ended = useRef<((end: StreamEnd) => void) | null>(null);
	const written = useRef("");
	useEffect(() => () => current.current?.abort(), []);

	const start = useCallback((path: string, options: Options) => {
		if (current.current) return;
		const controller = new AbortController();
		current.current = controller;
		ended.current = options.onEnd ?? null;
		written.current = "";
		let step: string | undefined;
		let frame = 0;
		let failed: ApiError | null = null;
		let isDone = false;
		setRun({ status: "streaming", text: "" });
		const show = () => {
			frame = 0;
			setRun({ status: "streaming", text: written.current, step });
		};
		postStream(
			path,
			({ event, data }) => {
				if (event === "delta") {
					written.current += (data as { text: string }).text;
					frame ||= requestAnimationFrame(show);
				} else if (event === "step") {
					step = (data as { step?: string }).step;
					cancelAnimationFrame(frame);
					show();
				} else if (event === "done") {
					isDone = true;
					options.onDone(data);
				} else if (event === "confirm") {
					isDone = true;
					options.onConfirm?.(data);
				} else if (event === "error") {
					failed = streamError(data);
				}
			},
			controller.signal,
			options.body,
		)
			.then(
				() => {
					// The connection ended before the answer did.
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
				current.current = null;
				setRun(failed ? { status: "failed", error: failed } : null);
				options.onEnd?.({
					status: failed ? "failed" : "done",
					text: written.current,
				});
				if (failed) onRequestError(failed);
			});
	}, []);

	const stop = useCallback(() => {
		if (!current.current) return;
		current.current.abort();
		current.current = null;
		setRun(null);
		ended.current?.({ status: "stopped", text: written.current });
	}, []);

	return { run, start, stop, isStreaming: run?.status === "streaming" };
}
