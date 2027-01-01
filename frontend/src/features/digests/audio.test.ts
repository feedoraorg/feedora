// SPDX-License-Identifier: AGPL-3.0-only

import { QueryClient } from "@tanstack/react-query";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { stopWatching, watchAudio } from "./audio";

const api = vi.hoisted(() => vi.fn());
vi.mock("../../lib/api", async (actual) => ({
	...(await actual<typeof import("../../lib/api")>()),
	api,
}));
vi.mock("../../app/router", () => ({ navigate: vi.fn() }));
const { ApiError } = await import("../../lib/api");

const page = Object.assign(new EventTarget(), { visibilityState: "visible" });

beforeEach(() => {
	vi.useFakeTimers();
	vi.stubGlobal("document", page);
});

afterEach(() => {
	stopWatching(1);
	vi.useRealTimers();
	vi.unstubAllGlobals();
});

test("audio is asked for every 2 s, less often after failures, and not out of view", async () => {
	api.mockResolvedValue({ episodes: [{ status: "making" }] });
	watchAudio(new QueryClient(), 1);
	await vi.advanceTimersByTimeAsync(6_000);
	expect(api).toHaveBeenCalledTimes(3);

	// The next fails, then those 2 s and 4 s after it.
	api.mockRejectedValue(new ApiError(502, "network_error", "down"));
	await vi.advanceTimersByTimeAsync(8_000);
	expect(api).toHaveBeenCalledTimes(6);
	await vi.advanceTimersByTimeAsync(7_999);
	expect(api).toHaveBeenCalledTimes(6);

	page.visibilityState = "hidden";
	await vi.advanceTimersByTimeAsync(600_000);
	expect(api).toHaveBeenCalledTimes(6);
	page.visibilityState = "visible";
	page.dispatchEvent(new Event("visibilitychange"));
	await vi.advanceTimersByTimeAsync(0);
	expect(api).toHaveBeenCalledTimes(7);
});
