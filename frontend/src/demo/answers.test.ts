// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test, vi } from "vitest";
import { failure } from "../lib/api";
import { eventReader } from "../lib/stream";
import {
	type Answers,
	answer,
	answerKey,
	atVisit,
	HOST,
	pieces,
	withOrigin,
} from "./answers";

const URL_OF = (path: string) => new URL(path, "https://demo.example.com");

const ANSWERS: Answers = {
	answers: {
		"GET /api/items?top=true&view=stream": {
			status: 200,
			json: { items: [1] },
		},
		"POST /api/items/1/summary": {
			status: 200,
			events: [
				{
					event: "delta",
					data: { text: "One two three four five six seven." },
				},
				{ event: "done", data: { cost: null } },
			],
		},
		"DELETE /api/items/1/chat": { status: 204, json: null },
		"GET /api/items/1/summary/size": {
			status: 400,
			json: { code: "ai_not_configured", detail: "No model." },
		},
	},
};

test("answerKey is the same whatever the query's order or the method's case", () => {
	expect(answerKey("get", URL_OF("/api/items?view=stream&top=true"))).toBe(
		answerKey("GET", URL_OF("/api/items?top=true&view=stream")),
	);
	expect(answerKey("POST", URL_OF("/api/items/1/summary"))).toBe(
		"POST /api/items/1/summary",
	);
});

test("a recorded answer is given back as the server gave it", async () => {
	const response = answer(
		ANSWERS,
		"GET",
		URL_OF("/api/items?view=stream&top=true"),
	);
	expect(response.status).toBe(200);
	expect(await response.json()).toEqual({ items: [1] });
	const empty = answer(ANSWERS, "DELETE", URL_OF("/api/items/1/chat"));
	expect([empty.status, await empty.text()]).toEqual([204, ""]);
});

test("what wasn't recorded is not available in the demo", async () => {
	const page = await failure(answer(ANSWERS, "GET", URL_OF("/api/items/99")));
	expect([page.status, page.code, page.message]).toEqual([
		404,
		"demo_read_only",
		"Not available in the demo.",
	]);
	const change = await failure(
		answer(ANSWERS, "PATCH", URL_OF("/api/settings")),
	);
	expect([change.status, change.code]).toEqual([403, "demo_read_only"]);
});

test("pieces cuts a text after spaces, and keeps all of it", () => {
	const text = "A summary that is long enough to be written in a few pieces.";
	const parts = pieces(text);
	expect(parts.length).toBeGreaterThan(1);
	expect(parts.join("")).toBe(text);
	expect(parts.slice(0, -1).every((part) => part.endsWith(" "))).toBe(true);
	expect(pieces("")).toEqual([]);
});

test("a recorded stream plays back as it was written, in pieces", async () => {
	vi.useFakeTimers();
	try {
		const response = answer(ANSWERS, "POST", URL_OF("/api/items/1/summary"));
		expect(response.headers.get("Content-Type")).toBe("text/event-stream");
		const text = response.text();
		await vi.runAllTimersAsync();
		const events = eventReader()(await text);
		const deltas = events.filter(({ event }) => event === "delta");
		expect(deltas.length).toBeGreaterThan(1);
		expect(
			deltas.map(({ data }) => (data as { text: string }).text).join(""),
		).toBe("One two three four five six seven.");
		expect(events.at(-1)).toEqual({ event: "done", data: { cost: null } });
	} finally {
		vi.useRealTimers();
	}
});

test("a stream stops when its request is aborted", async () => {
	vi.useFakeTimers();
	try {
		const abort = new AbortController();
		const response = answer(
			ANSWERS,
			"POST",
			URL_OF("/api/items/1/summary"),
			abort.signal,
		);
		const reader = response.body?.getReader();
		expect((await reader?.read())?.done).toBe(false);
		abort.abort(new DOMException("Stopped", "AbortError"));
		await expect(reader?.read()).rejects.toThrow("Stopped");
	} finally {
		vi.useRealTimers();
	}
});

test("a recorded refusal is given back as the problem it was", async () => {
	const refused = await failure(
		answer(ANSWERS, "GET", URL_OF("/api/items/1/summary/size")),
	);
	expect([refused.status, refused.code]).toEqual([400, "ai_not_configured"]);
});

test("the demo's own address is put back, also in a video's encoded poster", () => {
	const link = (origin: string) =>
		`${origin}/demo/files/v.mp4#feedora-media&poster=${encodeURIComponent(`${origin}/demo/files/p.jpg`)}`;
	expect(withOrigin(link(HOST), "https://demo.example.com")).toBe(
		link("https://demo.example.com"),
	);
});

test("times move by what has passed since the recording, but not in a text", () => {
	const text = JSON.stringify({
		recorded_at: "2026-12-20T10:00:00.000Z",
		published_at: "2026-12-20T08:30:00Z",
		next_at: "2026-12-20T23:00:00Z",
		text: 'It wrote "2026-12-20T08:30:00Z" at 2026-12-20T08:30:00Z',
	});
	const moved = JSON.parse(atVisit(text, new Date("2027-01-03T12:00:00Z")));
	expect(moved.published_at).toBe("2027-01-03T10:30:00Z");
	expect(moved.next_at).toBe("2027-01-04T01:00:00Z");
	expect(moved.text).toBe(JSON.parse(text).text);
	expect(atVisit('{"at":"2026-12-20T08:30:00Z"}', new Date())).toBe(
		'{"at":"2026-12-20T08:30:00Z"}',
	);
});
