import { expect, test } from "vitest";
import { queryClient } from "../../app/queryClient";
import { ApiError } from "../../lib/api";
import { isNetworkError, isNewVersion, retryDelay } from "./status";

test("retries wait 2 s, doubling up to the 60 s poll interval", () => {
	const waits = [0, 1, 2, 3, 4, 5, 6, 20].map(retryDelay);
	expect(waits).toEqual([2, 4, 8, 16, 32, 60, 60, 60].map((s) => s * 1000));
});

test("only an unreachable server is a network error", () => {
	expect(isNetworkError(new ApiError(0, "network_error", ""))).toBe(true);
	expect(isNetworkError(new ApiError(502, "network_error", ""))).toBe(true);
	expect(isNetworkError(new ApiError(401, "unauthorized", ""))).toBe(false);
	expect(isNetworkError(new TypeError("Failed to fetch"))).toBe(false);
});

test("a new version is a known server version other than the bundle's", () => {
	expect(isNewVersion(undefined, "0.1.0")).toBe(false);
	expect(isNewVersion("0.1.0", "0.1.0")).toBe(false);
	expect(isNewVersion("0.1.1", "0.1.0")).toBe(true);
	expect(isNewVersion("0.1.0", "0.1.1")).toBe(true);
});

test("the bundle knows its version", () => {
	expect(import.meta.env.FEEDORA_VERSION).toMatch(/^\d+\.\d+\.\d+/);
});

test("queries leave network errors to the status poll", () => {
	const retry = queryClient.getDefaultOptions().queries?.retry;
	if (typeof retry !== "function") throw new Error("retry is not a function");
	const network = new ApiError(0, "network_error", "");
	const server = new ApiError(500, "unknown", "");
	expect(retry(0, network)).toBe(false);
	expect([0, 1, 2, 3].map((n) => retry(n, server))).toEqual([
		true,
		true,
		true,
		false,
	]);
});
