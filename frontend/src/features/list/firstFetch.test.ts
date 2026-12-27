// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import { awaitsFirstFetch } from "./firstFetch";

const source = (
	id: number,
	fetched: boolean,
	kind: "rss" | "pages" = "rss",
	status: "active" | "paused" | "gone" = "active",
) => ({ id, kind, status, fetched });

test("a source's view waits for its own first fetch", () => {
	const sources = [source(1, true), source(2, false)];
	expect(awaitsFirstFetch({ view: "source", id: 2 }, sources)).toBe(true);
	expect(awaitsFirstFetch({ view: "source", id: 1 }, sources)).toBe(false);
});

test("Stream waits only until a first source is fetched", () => {
	expect(
		awaitsFirstFetch({ view: "stream" }, [source(1, false), source(2, false)]),
	).toBe(true);
	// Saved pages is never fetched.
	expect(
		awaitsFirstFetch({ view: "stream" }, [
			source(1, false, "pages"),
			source(2, false),
		]),
	).toBe(true);
	expect(
		awaitsFirstFetch({ view: "stream" }, [source(1, true), source(2, false)]),
	).toBe(false);
	expect(awaitsFirstFetch({ view: "stream" })).toBe(false);
});

test("nothing waits for a source that won't be fetched", () => {
	const sources = [
		source(1, false, "pages"),
		source(2, false, "rss", "paused"),
		source(3, false, "rss", "gone"),
	];
	expect(awaitsFirstFetch({ view: "stream" }, sources)).toBe(false);
	expect(awaitsFirstFetch({ view: "source", id: 2 }, sources)).toBe(false);
});

test("other views never wait", () => {
	const sources = [source(1, false)];
	expect(awaitsFirstFetch({ view: "topic", id: 1 }, sources)).toBe(false);
	expect(awaitsFirstFetch({ view: "saved", id: 1 }, sources)).toBe(false);
	expect(awaitsFirstFetch({ view: "starred" }, sources)).toBe(false);
});
