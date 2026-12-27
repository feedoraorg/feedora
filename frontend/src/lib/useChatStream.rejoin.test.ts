// SPDX-License-Identifier: AGPL-3.0-only

import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ApiError } from "./api";
import { REJOIN_WAITS, rejoinWait } from "./rejoin";
import type { StreamEvent } from "./stream";
import { createChatStream, type StreamEnd } from "./useChatStream";

// No browser here: a frame comes at once, and the page is in view unless a
// test hides it.
vi.stubGlobal("requestAnimationFrame", (show: () => void) => {
	show();
	return 0;
});
vi.stubGlobal("cancelAnimationFrame", () => {});
const page = new EventTarget() as EventTarget & { visibilityState: string };
page.visibilityState = "visible";
vi.stubGlobal("document", page);

const requestError = vi.hoisted(() => vi.fn());
vi.mock("../app/queryClient", () => ({ onRequestError: requestError }));

type Call = {
	path: string;
	method?: string;
	send: (event: StreamEvent) => void;
	end: () => void;
	lose: () => void;
};
const calls = vi.hoisted(() => [] as Call[]);
vi.mock("./stream", async (actual) => ({
	...(await actual<typeof import("./stream")>()),
	fetchStream: (
		path: string,
		onEvent: (event: StreamEvent) => void,
		signal: AbortSignal,
		_body: unknown,
		method: string | undefined,
	) =>
		new Promise<void>((resolve, reject) => {
			calls.push({
				path,
				method,
				send: onEvent,
				end: resolve,
				lose: () =>
					reject(new ApiError(0, "network_error", "Can't be reached.")),
			});
			signal.addEventListener("abort", () =>
				reject(new DOMException("Aborted", "AbortError")),
			);
		}),
}));

beforeEach(() => {
	// Frames stay as stubbed above.
	vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
	calls.length = 0;
	requestError.mockClear();
	page.visibilityState = "visible";
});
afterEach(() => {
	vi.useRealTimers();
});

function last(): Call {
	const call = calls[calls.length - 1];
	if (!call) throw new Error("No stream asked yet");
	return call;
}

function writing() {
	const stream = createChatStream();
	const ends: StreamEnd[] = [];
	const done = vi.fn();
	stream.start("/api/digests", {
		onDone: done,
		onEnd: (end) => ends.push(end),
		rejoin: { path: "/api/digests/writing", wait: rejoinWait },
	});
	last().send({ event: "delta", data: { text: "Une journée" } });
	return { stream, ends, done };
}

test("a lost digest is followed again until Feedora answers, its text kept", async () => {
	const { stream, ends, done } = writing();
	// Back from the background: the network isn't there yet.
	last().lose();
	await vi.advanceTimersByTimeAsync(0);
	expect(calls).toHaveLength(2);
	expect(last()).toMatchObject({ path: "/api/digests/writing", method: "GET" });
	last().lose();
	await vi.advanceTimersByTimeAsync(0);
	// Still writing, its text shown, while it waits to try again.
	expect(stream.run()).toEqual({
		status: "streaming",
		text: "Une journée",
		step: undefined,
	});
	await vi.advanceTimersByTimeAsync(REJOIN_WAITS[1] ?? 0);
	expect(calls).toHaveLength(3);
	// Written meanwhile: its events again from the first, then done.
	last().send({ event: "delta", data: { text: "Une journée chargée." } });
	last().send({ event: "done", data: { id: 7 } });
	last().end();
	await vi.advanceTimersByTimeAsync(0);
	expect(done).toHaveBeenCalledWith({ id: 7 });
	expect(ends).toEqual([{ status: "done", text: "Une journée chargée." }]);
	expect(stream.run()).toBeNull();
	expect(requestError).not.toHaveBeenCalled();
});

test("it waits for the page to be in view before following again", async () => {
	writing();
	page.visibilityState = "hidden";
	last().lose();
	await vi.advanceTimersByTimeAsync(60_000);
	expect(calls).toHaveLength(1);
	page.visibilityState = "visible";
	page.dispatchEvent(new Event("visibilitychange"));
	await vi.advanceTimersByTimeAsync(0);
	expect(calls).toHaveLength(2);
});

test("it says Feedora can't be reached once its tries are spent", async () => {
	const { stream, ends } = writing();
	for (const wait of REJOIN_WAITS) {
		last().lose();
		await vi.advanceTimersByTimeAsync(wait);
	}
	expect(calls).toHaveLength(REJOIN_WAITS.length + 1);
	last().lose();
	await vi.advanceTimersByTimeAsync(0);
	expect(stream.run()?.status).toBe("failed");
	expect(ends.map((end) => end.status)).toEqual(["failed"]);
	expect(requestError).toHaveBeenCalledTimes(1);
});

test("a stream lost before its job said anything is not followed", async () => {
	const stream = createChatStream();
	const ends: StreamEnd[] = [];
	stream.start("/api/digests", {
		onDone: () => {},
		onEnd: (end) => ends.push(end),
		rejoin: { path: "/api/digests/writing", wait: rejoinWait },
	});
	last().lose();
	await vi.advanceTimersByTimeAsync(0);
	expect(calls).toHaveLength(1);
	expect(ends.map((end) => end.status)).toEqual(["failed"]);
});

test("Stop while it waits ends it as stopped, followed no more", async () => {
	const { stream, ends } = writing();
	page.visibilityState = "hidden";
	last().lose();
	await vi.advanceTimersByTimeAsync(0);
	stream.stop();
	page.visibilityState = "visible";
	page.dispatchEvent(new Event("visibilitychange"));
	await vi.advanceTimersByTimeAsync(60_000);
	expect(calls).toHaveLength(1);
	expect(ends).toEqual([{ status: "stopped", text: "Une journée" }]);
});

test("the text stays shown until the job's events come again", async () => {
	const { stream, ends } = writing();
	last().lose();
	await vi.advanceTimersByTimeAsync(0);
	expect(stream.run()).toMatchObject({ text: "Une journée" });
	// Stopped before they came: what was shown is what it wrote.
	stream.stop();
	expect(ends).toEqual([{ status: "stopped", text: "Une journée" }]);
});

test("a problem the server told is not followed again", async () => {
	const { stream } = writing();
	last().send({ event: "error", data: { code: "digest_stopped", detail: "" } });
	last().lose();
	await vi.advanceTimersByTimeAsync(60_000);
	expect(calls).toHaveLength(1);
	const run = stream.run();
	expect(run?.status === "failed" && run.error.code).toBe("digest_stopped");
});
