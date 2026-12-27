// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test, vi } from "vitest";
import type { StreamEvent } from "./stream";
import { createChatStream, type StreamEnd } from "./useChatStream";

// No browser here: a frame comes at once.
vi.stubGlobal("requestAnimationFrame", (show: () => void) => {
	show();
	return 0;
});
vi.stubGlobal("cancelAnimationFrame", () => {});

// A stream that stays open until the test ends it, or its signal aborts.
const open = vi.hoisted(() => ({
	send: (_event: { event: string; data: unknown }) => {},
	end: () => {},
}));
vi.mock("./stream", async (actual) => ({
	...(await actual<typeof import("./stream")>()),
	fetchStream: (
		_path: string,
		onEvent: (event: StreamEvent) => void,
		signal: AbortSignal,
	) =>
		new Promise<void>((resolve, reject) => {
			open.send = onEvent;
			open.end = resolve;
			signal.addEventListener("abort", () =>
				reject(new DOMException("Aborted", "AbortError")),
			);
		}),
}));

function started() {
	const stream = createChatStream();
	const ends: StreamEnd[] = [];
	const done = vi.fn();
	stream.start("/api/digests", {
		onDone: done,
		onEnd: (end) => ends.push(end),
	});
	open.send({ event: "delta", data: { text: "Une journée" } });
	return { stream, ends, done };
}

test("stop ends the stream as stopped, with what it wrote", async () => {
	const { stream, ends } = started();
	stream.stop();
	await Promise.resolve();
	expect(stream.run()).toBeNull();
	expect(ends).toEqual([{ status: "stopped", text: "Une journée" }]);
});

test("abort ends nothing: the stream's owner is gone", async () => {
	const { stream, ends } = started();
	stream.abort();
	await new Promise((r) => setTimeout(r));
	expect(ends).toEqual([]);
	// It can start again.
	stream.start("/api/digests", { onDone: () => {} });
	expect(stream.run()).toEqual({ status: "streaming", text: "" });
});

test("a stream with no component goes on to its end", async () => {
	const { stream, ends, done } = started();
	const seen = vi.fn();
	stream.subscribe(seen);
	open.send({ event: "done", data: { id: 5 } });
	open.end();
	await new Promise((r) => setTimeout(r));
	expect(done).toHaveBeenCalledWith({ id: 5 });
	expect(ends).toEqual([{ status: "done", text: "Une journée" }]);
	expect(stream.run()).toBeNull();
	expect(seen).toHaveBeenCalled();
});

test("clear forgets a failure, never a stream under way", async () => {
	const { stream } = started();
	stream.clear();
	expect(stream.run()?.status).toBe("streaming");
	open.send({ event: "error", data: { code: "ai_bad_key", detail: "No." } });
	open.end();
	await new Promise((r) => setTimeout(r));
	expect(stream.run()?.status).toBe("failed");
	stream.clear();
	expect(stream.run()).toBeNull();
});

test("a draft shows after the text sent, until the next part replaces it", () => {
	const { stream } = started();
	open.send({ event: "draft", data: { keep: 0, text: " char" } });
	expect(stream.run()).toEqual({
		status: "streaming",
		text: "Une journée char",
	});
	// Only its new words, kept by UTF-16 units as the server counts them.
	open.send({ event: "draft", data: { keep: 5, text: "gée 🎉" } });
	open.send({ event: "draft", data: { keep: 11, text: "!" } });
	expect(stream.run()).toEqual({
		status: "streaming",
		text: "Une journée chargée 🎉!",
	});
	open.send({ event: "delta", data: { text: " chargée." } });
	expect(stream.run()).toEqual({
		status: "streaming",
		text: "Une journée chargée.",
	});
});

test("a part replaces the text its deltas showed", () => {
	const stream = createChatStream();
	const parts = vi.fn();
	stream.start("/api/items/1/translation", { onDone: () => {}, onPart: parts });
	open.send({ event: "delta", data: { text: "# Titre\n\nUn" } });
	open.send({ event: "part", data: { index: 0, text: "Un texte." } });
	expect(parts).toHaveBeenCalledWith({ index: 0, text: "Un texte." });
	expect(stream.run()).toEqual({ status: "streaming", text: "" });
	open.send({ event: "delta", data: { text: "Deux" } });
	expect(stream.run()).toEqual({ status: "streaming", text: "Deux" });
	stream.abort();
});
