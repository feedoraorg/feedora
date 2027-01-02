// SPDX-License-Identifier: AGPL-3.0-only

import { QueryClient } from "@tanstack/react-query";
import { expect, test, vi } from "vitest";
import { queryClient } from "../../app/queryClient";
import { ApiError } from "../../lib/api";
import type { Status } from "../../lib/apiTypes";
import {
	isNetworkError,
	isNewVersion,
	retryDelay,
	STATUS_KEY,
	setStatusList,
	statusQuery,
} from "./status";

test("retries wait 2 s, doubling up to the 60 s poll interval", () => {
	const waits = [0, 1, 2, 3, 4, 5, 6, 20].map((failures) =>
		retryDelay(failures),
	);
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

test("another list's marker clears the new counts and polls again", () => {
	const client = new QueryClient();
	const refetch = vi.spyOn(client, "refetchQueries").mockResolvedValue();
	const counted = { new: { stream: 2, sources: [] } } as unknown as Status;
	client.setQueryData(STATUS_KEY, counted);

	// The first list: the poll had no marker, so it counted nothing.
	setStatusList("first", { view: "stream" }, client);
	expect(statusQuery()).toEqual({ since: "first", view: "stream" });
	expect(refetch).not.toHaveBeenCalled();

	client.setQueryData(STATUS_KEY, counted);
	setStatusList("first", { view: "stream" }, client);
	expect(client.getQueryData<Status>(STATUS_KEY)?.new).toEqual(counted.new);

	setStatusList("second", { view: "stream" }, client);
	expect(client.getQueryData<Status>(STATUS_KEY)?.new).toBeNull();
	expect(refetch).toHaveBeenCalledWith({ queryKey: STATUS_KEY });
	setStatusList(null, null, client);
	expect(refetch).toHaveBeenCalledTimes(2);
});

test("another list with the same marker clears only its own count", async () => {
	const client = new QueryClient();
	const refetch = vi.spyOn(client, "refetchQueries").mockResolvedValue();
	setStatusList("marker", { view: "source", id: 1 }, client);
	const counted = { new: { stream: 2 }, new_unread: 1 } as unknown as Status;
	client.setQueryData(STATUS_KEY, counted);

	setStatusList("marker", { view: "source", id: 1 }, client);
	expect(client.getQueryData(STATUS_KEY)).toBe(counted);

	setStatusList("marker", { view: "source", id: 2 }, client);
	expect(statusQuery()).toEqual({ since: "marker", view: "source", id: 2 });
	expect(client.getQueryData(STATUS_KEY)).toEqual({
		new: { stream: 2 },
		new_unread: null,
	});
	expect(refetch).not.toHaveBeenCalled();

	// A poll under way would answer for the list before.
	void client.fetchQuery({
		queryKey: STATUS_KEY,
		queryFn: () => new Promise<Status>(() => {}),
	});
	setStatusList("marker", { view: "stream" }, client);
	expect(refetch).toHaveBeenCalledOnce();
	setStatusList(null, null, client);
});
