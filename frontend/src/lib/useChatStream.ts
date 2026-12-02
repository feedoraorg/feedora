import { useEffect, useState, useSyncExternalStore } from "react";
import { onRequestError } from "../app/queryClient";
import { ApiError } from "./api";
import { t } from "./i18n";
import { fetchStream, streamError } from "./stream";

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
	/** GET joins a stream already on its way; POST, the default, starts it. */
	method?: "GET" | "POST";
	body?: unknown;
	/** The `done` event's data. */
	onDone: (data: unknown) => void;
	/** The `confirm` event's data: the call asks first, and ends without
	    one (a big discussion summary). */
	onConfirm?: (data: unknown) => void;
	onEnd?: (end: StreamEnd) => void;
};

/** A streamed AI answer that no component owns: its text is shown at most
    once per frame. `start` does nothing while one streams. `stop` aborts it
    and ends it as `stopped`; `abort` only aborts it, as a page that goes
    away does. A failure stays in `run` until the next start, and goes to
    the app's error handling too (sign-in, connection banner). */
export type ChatStream = {
	run: () => StreamRun | null;
	subscribe: (listener: () => void) => () => void;
	start: (path: string, options: Options) => void;
	stop: () => void;
	abort: () => void;
	/** Forgets a failure, once it has been told. */
	clear: () => void;
};

export function createChatStream(): ChatStream {
	let run: StreamRun | null = null;
	let current: AbortController | null = null;
	let ended: ((end: StreamEnd) => void) | null = null;
	let written = "";
	const listeners = new Set<() => void>();
	const setRun = (next: StreamRun | null) => {
		run = next;
		for (const listener of listeners) listener();
	};

	const start = (path: string, options: Options) => {
		if (current) return;
		const controller = new AbortController();
		current = controller;
		ended = options.onEnd ?? null;
		written = "";
		// A digest's part being written (`draft` events), after `written`.
		let draft = "";
		let step: string | undefined;
		let frame = 0;
		let failed: ApiError | null = null;
		let isDone = false;
		setRun({ status: "streaming", text: "" });
		const show = () => {
			frame = 0;
			setRun({ status: "streaming", text: written + draft, step });
		};
		fetchStream(
			path,
			({ event, data }) => {
				if (event === "delta") {
					written += (data as { text: string }).text;
					draft = "";
					frame ||= requestAnimationFrame(show);
				} else if (event === "draft") {
					const { keep, text } = data as { keep: number; text: string };
					draft = draft.slice(0, keep) + text;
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
			options.method,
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
				current = null;
				setRun(failed ? { status: "failed", error: failed } : null);
				options.onEnd?.({
					status: failed ? "failed" : "done",
					text: written,
				});
				if (failed) onRequestError(failed);
			});
	};

	const abort = () => {
		current?.abort();
		current = null;
	};

	const stop = () => {
		if (!current) return;
		abort();
		setRun(null);
		ended?.({ status: "stopped", text: written });
	};

	return {
		run: () => run,
		subscribe: (listener) => {
			listeners.add(listener);
			return () => listeners.delete(listener);
		},
		start,
		stop,
		abort,
		clear: () => {
			if (run?.status === "failed") setRun(null);
		},
	};
}

/** A streamed AI answer, summary or chat (architecture §11.5), which ends
    with its component: leaving it aborts the stream. */
export function useChatStream() {
	const [stream] = useState(createChatStream);
	useEffect(() => stream.abort, [stream]);
	return useStream(stream);
}

/** A stream's state for a component, with its controls. */
export function useStream(stream: ChatStream) {
	const run = useSyncExternalStore(stream.subscribe, stream.run);
	return {
		run,
		start: stream.start,
		stop: stream.stop,
		isStreaming: run?.status === "streaming",
	};
}
