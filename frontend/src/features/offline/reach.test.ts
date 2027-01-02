// SPDX-License-Identifier: AGPL-3.0-only

import { afterEach, beforeEach, expect, test, vi } from "vitest";

const answers = vi.hoisted(() => ({ answer: vi.fn() }));
vi.mock("./answers", () => answers);
vi.mock("./device", () => ({ libraryFacts: () => ({ at: 1, articles: 1 }) }));

const lost = () => Object.assign(new Error("lost"), { code: "network_error" });

// A module of its own for each test: it remembers what it found.
let reach: typeof import("./reach");
beforeEach(async () => {
	vi.useFakeTimers({ now: 0 });
	vi.resetModules();
	reach = await import("./reach");
	answers.answer.mockReset().mockResolvedValue("kept");
});
afterEach(() => void vi.useRealTimers());

const LIST = "/api/items?view=stream";

/** A request answered after `ms`, as lib/api.ts tells of it. */
const answerAfter = (ms: number) => () =>
	new Promise<string>((resolve) =>
		setTimeout(() => {
			reach.foundFeedora();
			resolve("fresh");
		}, ms),
	);

/** The page is open for long, and Feedora answered it. */
async function settle() {
	await vi.advanceTimersByTimeAsync(60_000);
	reach.foundFeedora();
	await vi.advanceTimersByTimeAsync(1000);
}

/** What the request gives, and after how long. */
async function timed(ask: () => Promise<string>, url = LIST) {
	const start = performance.now();
	let end = 0;
	const answer = reach
		.serverOrKept(url, ask, lost)
		.catch((error: Error) => error.message)
		.finally(() => {
			end = performance.now();
		});
	await vi.advanceTimersByTimeAsync(60_000);
	return [await answer, end - start];
}

test("the server's answer wins while it comes in time", async () => {
	await settle();
	expect(await timed(answerAfter(2000))).toEqual(["fresh", 2000]);
	expect(reach.isFeedoraAway()).toBe(false);
});

test("a lost request gets the kept answer at once", async () => {
	await settle();
	const ask = async () => {
		reach.lostFeedora();
		throw lost();
	};
	expect(await timed(ask)).toEqual(["kept", 0]);
	expect(reach.isFeedoraAway()).toBe(true);
});

test("an answer that refuses stays the server's", async () => {
	await settle();
	const ask = async () => {
		throw Object.assign(new Error("refused"), { code: "not_found" });
	};
	expect(await timed(ask)).toEqual(["refused", 0]);
	expect(answers.answer).not.toHaveBeenCalled();
});

test("a silent server is given 3 seconds, then isn't asked", async () => {
	await settle();
	const silent = vi.fn(() => new Promise<string>(() => {}));
	expect(await timed(silent)).toEqual(["kept", 3000]);
	expect(reach.isFeedoraAway()).toBe(true);
	expect(await timed(silent)).toEqual(["kept", 0]);
	expect(silent).toHaveBeenCalledOnce();
});

test("as a page opens, the 3 seconds run from its start", async () => {
	const silent = () => new Promise<string>(() => {});
	await vi.advanceTimersByTimeAsync(2100);
	expect(await timed(silent)).toEqual(["kept", 900]);
});

test("one slow request among others isn't a silent server", async () => {
	await settle();
	setTimeout(reach.foundFeedora, 2000);
	setTimeout(reach.foundFeedora, 5000);
	expect(await timed(answerAfter(7000))).toEqual(["fresh", 7000]);
});

test("a slow server is given more time after each late answer", async () => {
	await settle();
	expect(await timed(answerAfter(5000))).toEqual(["kept", 3000]);
	// Its answer came since.
	expect(reach.isFeedoraAway()).toBe(false);
	expect(await timed(answerAfter(5000))).toEqual(["fresh", 5000]);
});

test("what isn't kept fails once the server stays silent", async () => {
	await settle();
	answers.answer.mockResolvedValue(undefined);
	const silent = () => new Promise<string>(() => {});
	expect(await timed(silent)).toEqual(["lost", 6000]);
	// Unless it answers meanwhile.
	setTimeout(reach.foundFeedora, 4000);
	expect(await timed(answerAfter(8000))).toEqual(["fresh", 8000]);
});

test("the status is always the server's", async () => {
	await settle();
	const ask = async () => {
		reach.lostFeedora();
		throw lost();
	};
	expect(await timed(ask, "/api/status?since=x")).toEqual(["lost", 0]);
	expect(answers.answer).not.toHaveBeenCalled();
	expect(await timed(answerAfter(9000), "/api/status")).toEqual([
		"fresh",
		9000,
	]);
	expect(reach.isFeedoraAway()).toBe(false);
});
