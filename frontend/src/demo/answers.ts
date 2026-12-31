// SPDX-License-Identifier: AGPL-3.0-only

// The demo's answers (architecture §4, Demo): every `/api` request of the
// demo build is answered from a file of answers recorded from a real server
// running the demo database, so the demo needs no server. Pictures, audio
// and downloads, which the page loads without `fetch`, are files at their
// own `/api` addresses on the demo's host.

/** One recorded answer: JSON (`null` for a 204), or a stream's events. */
export type Recorded =
	| { status: number; json: unknown }
	| { status: number; events: { event: string; data: unknown }[] };

/** Stands for the demo's own address in the answers' files (pictures,
    audio), which the recorder can't know: put back as they load. */
export const HOST = "https://feedora-demo.invalid";

/** The answers file's text with the demo's own address, `origin`, in place of
    HOST, also where a video link's fragment names its poster encoded. */
export function withOrigin(text: string, origin: string): string {
	return text
		.replaceAll(HOST, origin)
		.replaceAll(encodeURIComponent(HOST), encodeURIComponent(origin));
}

/** The answers file's text with every time moved by what has passed since they
    were recorded (its `recorded_at`), so that the articles stay as recent as
    on that day. A time is a whole value: those written in a text stay. */
export function atVisit(text: string, now: Date): string {
	const at = /"recorded_at":"([^"]+)"/.exec(text)?.[1];
	if (!at) return text;
	const passed = now.getTime() - Date.parse(at);
	return text.replace(
		/(?<!\\)"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ)"/g,
		(_, time: string) =>
			`"${new Date(Date.parse(time) + passed).toISOString().slice(0, 19)}Z"`,
	);
}

/** The answers file, `/demo/answers.json`, by `answerKey`. */
export type Answers = { answers: Record<string, Recorded> };

/** How an answer is found: the method and the path with its query, the
    query's names in order, so that `?b=1&a=2` and `?a=2&b=1` are one. A
    request's body isn't part of it: a change has one answer whatever it
    sends. */
export function answerKey(method: string, url: URL): string {
	const params = [...url.searchParams].sort(([a], [b]) =>
		a < b ? -1 : a > b ? 1 : 0,
	);
	const query = new URLSearchParams(params).toString();
	return `${method.toUpperCase()} ${url.pathname}${query ? `?${query}` : ""}`;
}

/** A problem answer, as the server writes one (architecture §16). */
export function problem(status: number, code: string): Response {
	return new Response(JSON.stringify({ code, detail: code }), {
		status,
		headers: { "Content-Type": "application/problem+json" },
	});
}

// A streamed text plays back in pieces of about this many characters, one
// every PIECE_MS, so that summaries and chat answers appear as they write.
const PIECE_CHARS = 24;
const PIECE_MS = 30;

/** `text` cut after spaces into pieces of about PIECE_CHARS characters. */
export function pieces(text: string): string[] {
	const parts: string[] = [];
	let start = 0;
	while (start < text.length) {
		const space = text.indexOf(" ", start + PIECE_CHARS);
		const end = space === -1 ? text.length : space + 1;
		parts.push(text.slice(start, end));
		start = end;
	}
	return parts;
}

/** The server-sent events a recorded stream plays back: each `delta`'s text
    in pieces, the other events as they were. */
function playback(events: { event: string; data: unknown }[]): string[] {
	return events.flatMap(({ event, data }) => {
		const text = (data as { text?: unknown } | null)?.text;
		const parts =
			event === "delta" && typeof text === "string"
				? pieces(text).map((piece) => ({ ...(data as object), text: piece }))
				: [data];
		return parts.map(
			(part) => `event: ${event}\ndata: ${JSON.stringify(part)}\n\n`,
		);
	});
}

/** The response for a recorded answer; a stream stops when `signal` aborts. */
export function respond(recorded: Recorded, signal?: AbortSignal): Response {
	const { status } = recorded;
	if ("json" in recorded) {
		return status === 204
			? new Response(null, { status })
			: new Response(JSON.stringify(recorded.json), {
					status,
					// A refusal, such as a model not set up, is a problem.
					headers: {
						"Content-Type":
							status >= 400 ? "application/problem+json" : "application/json",
					},
				});
	}
	const chunks = playback(recorded.events);
	const encoder = new TextEncoder();
	let timer: ReturnType<typeof setTimeout> | undefined;
	const body = new ReadableStream<Uint8Array>({
		start(controller) {
			const next = (index: number) => {
				if (signal?.aborted) return;
				if (index === chunks.length) {
					controller.close();
					return;
				}
				controller.enqueue(encoder.encode(chunks[index]));
				timer = setTimeout(() => next(index + 1), PIECE_MS);
			};
			signal?.addEventListener("abort", () => {
				clearTimeout(timer);
				controller.error(signal.reason);
			});
			next(0);
		},
		cancel() {
			clearTimeout(timer);
		},
	});
	return new Response(body, {
		status,
		headers: { "Content-Type": "text/event-stream" },
	});
}

/** The answer to a request of the demo: the recorded one, else
    `demo_read_only`, "Not available in the demo", for a change (403) or for
    a page nobody recorded (404). */
export function answer(
	answers: Answers,
	method: string,
	url: URL,
	signal?: AbortSignal,
): Response {
	const recorded = answers.answers[answerKey(method, url)];
	if (recorded) return respond(recorded, signal);
	// The recorder's check reads this (scripts/demo-record.ts).
	const isRead = method.toUpperCase() === "GET";
	console.warn(
		`demo: ${isRead ? "not recorded" : "refused"}: ${answerKey(method, url)}`,
	);
	return problem(isRead ? 404 : 403, "demo_read_only");
}
