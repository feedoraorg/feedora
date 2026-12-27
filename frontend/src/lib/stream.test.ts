// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import { eventReader, streamError } from "./stream";

test("eventReader keeps an event cut between chunks for the next", () => {
	const read = eventReader();
	expect(read('event: delta\ndata: {"text": "Hel')).toEqual([]);
	expect(
		read('lo"}\n\nevent: delta\r\ndata: {"text": "!"}\r\n\r\nevent: do'),
	).toEqual([
		{ event: "delta", data: { text: "Hello" } },
		{ event: "delta", data: { text: "!" } },
	]);
	expect(read('ne\ndata: {"cost": null}\n\n')).toEqual([
		{ event: "done", data: { cost: null } },
	]);
});

test("eventReader skips what isn't one of Feedora's events", () => {
	const read = eventReader();
	expect(read(": comment\n\nevent: delta\ndata: not json\n\n")).toEqual([]);
});

test("streamError reads an error event as api() reads a problem", () => {
	const known = streamError({ code: "ai_bad_key", detail: "Refused (401)." });
	expect([known.code, known.message]).toEqual([
		"ai_bad_key",
		"Your AI provider refused the API key.",
	]);
	const other = streamError({ code: "something_new", detail: "It broke." });
	expect([other.code, other.message]).toEqual(["something_new", "It broke."]);
	expect(streamError(null).code).toBe("unknown");
	const said = streamError({
		code: "something_new",
		detail: "No.",
		said: "Why",
	});
	expect(said.message).toBe("No. It said: “Why”");
});
