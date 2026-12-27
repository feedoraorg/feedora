// SPDX-License-Identifier: AGPL-3.0-only

import { apiUrl } from "../app/boot";
import { ApiError, failure, problemMessage } from "./api";
import { t } from "./i18n";

export type StreamEvent = { event: string; data: unknown };

/** Reads server-sent events from chunks of text: each call gives the events
    its chunk completes, keeping a partial one for the next (architecture
    §11.5). Feedora's events have one `event` and one JSON `data` line. */
export function eventReader(): (chunk: string) => StreamEvent[] {
	let pending = "";
	return (chunk) => {
		pending += chunk.replace(/\r\n?/g, "\n");
		const blocks = pending.split("\n\n");
		pending = blocks.pop() ?? "";
		const events: StreamEvent[] = [];
		for (const block of blocks) {
			let event = "message";
			let data = "";
			for (const line of block.split("\n")) {
				if (line.startsWith("event:")) event = line.slice(6).trim();
				else if (line.startsWith("data:")) data += line.slice(5).trim();
			}
			if (!data) continue;
			try {
				events.push({ event, data: JSON.parse(data) });
			} catch {
				// A line that isn't Feedora's: nothing to show.
			}
		}
		return events;
	};
}

/** The error an `error` event stands for, as `api()` makes it. */
export function streamError(data: unknown): ApiError {
	const { code, detail, said } = (data ?? {}) as {
		code?: unknown;
		detail?: unknown;
		said?: unknown;
	};
	const known = typeof code === "string" ? code : "unknown";
	return new ApiError(0, known, problemMessage(known, detail, said));
}

/** Asks a streaming route, POSTing `body`, if any, as JSON (or GETting it),
    and calls `onEvent` for each event as it arrives. A problem response or a
    lost connection rejects with an `ApiError`, as `api()` does; aborting
    `signal` rejects with its reason. */
export async function fetchStream(
	path: string,
	onEvent: (event: StreamEvent) => void,
	signal: AbortSignal,
	body?: unknown,
	method: "GET" | "POST" = "POST",
): Promise<void> {
	const lost = () => new ApiError(0, "network_error", t("error.network_error"));
	const init: RequestInit = { method, signal };
	if (body !== undefined) {
		init.headers = { "Content-Type": "application/json" };
		init.body = JSON.stringify(body);
	}
	const response = await fetch(apiUrl(path), init).catch((error) => {
		throw signal.aborted ? error : lost();
	});
	if (!response.ok) throw await failure(response);
	if (!response.body) throw lost();
	const read = eventReader();
	const decoder = new TextDecoder();
	const reader = response.body.getReader();
	for (;;) {
		const chunk = await reader.read().catch((error) => {
			throw signal.aborted ? error : lost();
		});
		if (chunk.done) break;
		for (const event of read(decoder.decode(chunk.value, { stream: true }))) {
			onEvent(event);
		}
	}
}
