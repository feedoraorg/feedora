// SPDX-License-Identifier: AGPL-3.0-only

import { afterEach, expect, expectTypeOf, test, vi } from "vitest";
import { ApiError, api, failedChange } from "./api";
import type { ItemState, Status } from "./apiTypes";

const PROBLEM = { "Content-Type": "application/problem+json" };

function reply(response: Response | Error) {
	const fetch = vi.fn(async () => {
		if (response instanceof Error) throw response;
		return response;
	});
	vi.stubGlobal("fetch", fetch);
	return fetch;
}

async function failure(promise: Promise<unknown>): Promise<ApiError> {
	const error = await promise.catch((e: unknown) => e);
	expect(error).toBeInstanceOf(ApiError);
	return error as ApiError;
}

afterEach(() => {
	vi.unstubAllGlobals();
});

test("returns the typed JSON response", async () => {
	const status = { version: "0.1.0", time_zone: "Europe/Paris" };
	const fetch = reply(Response.json(status));
	const result = await api("get", "/api/status");
	expectTypeOf(result).toEqualTypeOf<Status>();
	expect(result).toEqual(status);
	expect(fetch).toHaveBeenCalledWith("/api/status", {
		method: "GET",
		signal: undefined,
	});
});

test("sends the query parameters that have a value", async () => {
	const fetch = reply(Response.json({ items: [] }));
	await api("get", "/api/items", {
		query: { view: "source", id: 12, unread: true, cursor: null },
	});
	expect(fetch).toHaveBeenCalledWith(
		"/api/items?view=source&id=12&unread=true",
		{ method: "GET", signal: undefined },
	);
});

test("a 204 resolves to null", async () => {
	reply(new Response(null, { status: 204 }));
	expect(await api("get", "/api/status")).toBeNull();
});

test("a success that is not JSON is an unknown error", async () => {
	reply(new Response("<!doctype html>", { status: 200 }));
	const error = await failure(api("get", "/api/status"));
	expect([error.status, error.code]).toEqual([200, "unknown"]);
});

test("a success cut short is a lost connection", async () => {
	const body = new ReadableStream({
		start(controller) {
			controller.enqueue(new TextEncoder().encode('{"ids": [1,'));
			controller.error(new TypeError("network error"));
		},
	});
	reply(new Response(body, { status: 200 }));
	const error = await failure(api("get", "/api/status"));
	expect([error.status, error.code]).toEqual([0, "network_error"]);
});

test("a quick request gives up after 30 s, and stops with its signal", async () => {
	vi.useFakeTimers();
	try {
		const hanging = (_: string, { signal }: RequestInit) =>
			new Promise<Response>((_, reject) => {
				signal?.addEventListener("abort", () => reject(signal.reason));
			});
		vi.stubGlobal("fetch", hanging);
		const lost = failure(api("get", "/api/status", { isQuick: true }));
		await vi.advanceTimersByTimeAsync(30_000);
		expect((await lost).code).toBe("network_error");

		const { signal, abort } = stopper();
		const stopped = api("get", "/api/status", { isQuick: true, signal });
		abort();
		await expect(stopped).rejects.not.toBeInstanceOf(ApiError);
	} finally {
		vi.useRealTimers();
	}
});

function stopper() {
	const controller = new AbortController();
	return { signal: controller.signal, abort: () => controller.abort() };
}

test("says what can be added from the site whose address was refused", async () => {
	const problem = { code: "unsupported_url", detail: "No.", site: "x" };
	reply(Response.json(problem, { status: 422, headers: PROBLEM }));
	await expect(api("get", "/api/settings")).rejects.toThrow(
		"This address isn't supported. Add an account, not a single post.",
	);
	reply(
		Response.json(
			{ ...problem, site: "a_new_site" },
			{ status: 422, headers: PROBLEM },
		),
	);
	await expect(api("get", "/api/settings")).rejects.toThrow(
		/^This address isn't supported\.$/,
	);
});

test("maps a known problem code to its UI string", async () => {
	const problem = { code: "not_found", detail: "Not Found" };
	reply(Response.json(problem, { status: 404, headers: PROBLEM }));
	const error = await failure(api("get", "/api/status"));
	expect([error.status, error.code]).toEqual([404, "not_found"]);
	expect(error.message).toBe("This no longer exists.");
});

test("falls back to the detail for a code without a UI string", async () => {
	const problem = { code: "a_new_code", detail: "Something new failed." };
	reply(Response.json(problem, { status: 422, headers: PROBLEM }));
	const error = await failure(api("get", "/api/status"));
	expect([error.status, error.code]).toEqual([422, "a_new_code"]);
	expect(error.message).toBe("Something new failed.");
});

test("quotes another service's own words after the message", async () => {
	const problem = {
		code: "ai_spending_limit",
		detail: "It refused.",
		said: "You can only afford 1200 tokens.",
	};
	reply(Response.json(problem, { status: 502, headers: PROBLEM }));
	const error = await failure(api("get", "/api/status"));
	expect(error.message).toBe(
		"Your AI provider refused: spending limit or credit reached. It said: “You can only afford 1200 tokens.”",
	);
});

test("keeps the wait a refusal asks for", async () => {
	const problem = { code: "login_throttled", detail: "Wait." };
	reply(
		Response.json(problem, {
			status: 429,
			headers: { ...PROBLEM, "Retry-After": "16" },
		}),
	);
	const error = await failure(
		api("post", "/api/auth/login", {
			body: { username: "Reader", password: "x" },
		}),
	);
	expect([error.status, error.retryAfter]).toEqual([429, 16]);
});

test("has no wait without a valid Retry-After", async () => {
	const headers: Record<string, string>[] = [
		{},
		{ "Retry-After": "soon" },
		{ "Retry-After": "" },
		{ "Retry-After": "1e1" },
	];
	for (const header of headers) {
		const problem = { code: "login_throttled", detail: "Wait." };
		reply(
			Response.json(problem, {
				status: 429,
				headers: { ...PROBLEM, ...header },
			}),
		);
		const error = await failure(api("get", "/api/status"));
		expect(error.retryAfter).toBeNull();
	}
});

test("a response that is not a problem is an unknown error", async () => {
	reply(new Response("<h1>Internal Server Error</h1>", { status: 500 }));
	const error = await failure(api("get", "/api/status"));
	expect([error.status, error.code]).toEqual([500, "unknown"]);
	expect(error.message).toBe("Something went wrong. Try again.");
});

test.each([502, 503, 504])(
	"a proxy's %i while Feedora is down is a network error",
	async (status) => {
		reply(new Response("<h1>Bad Gateway</h1>", { status }));
		const error = await failure(api("get", "/api/status"));
		expect([error.status, error.code]).toEqual([status, "network_error"]);
	},
);

test("a body refused as too large says so, whoever refused it", async () => {
	reply(new Response("Content Too Large", { status: 413 }));
	const error = await failure(api("get", "/api/status"));
	expect([error.status, error.code]).toEqual([413, "content_too_large"]);
	expect(error.message).toBe("This is too large to send.");
});

test("a gateway status from Feedora itself keeps its problem code", async () => {
	const problem = { code: "provider_unavailable", detail: "Try later." };
	reply(Response.json(problem, { status: 503, headers: PROBLEM }));
	const error = await failure(api("get", "/api/status"));
	expect([error.status, error.code]).toEqual([503, "provider_unavailable"]);
});

test("an unreachable server is a network error", async () => {
	reply(new TypeError("Failed to fetch"));
	const error = await failure(api("get", "/api/status"));
	expect([error.status, error.code]).toEqual([0, "network_error"]);
	expect(error.message).toBe(
		"Feedora can't be reached. Check your connection and try again.",
	);
});

test("an aborted request rejects with the abort, not an ApiError", async () => {
	const controller = new AbortController();
	controller.abort();
	const abort = new DOMException("Aborted", "AbortError");
	reply(abort);
	const error = await api("get", "/api/status", {
		signal: controller.signal,
	}).catch((e: unknown) => e);
	expect(error).toBe(abort);
});

test("fills the path parameters and sends the body as JSON", async () => {
	const state = { read: true, starred: false, feedback: null };
	const fetch = reply(Response.json(state));
	const result = await api("put", "/api/items/{item_id}/state", {
		path: { item_id: 12 },
		body: { read: true, read_via: "open" },
	});
	expectTypeOf(result).toEqualTypeOf<ItemState>();
	expect(result).toEqual(state);
	expect(fetch).toHaveBeenCalledWith("/api/items/12/state", {
		method: "PUT",
		signal: undefined,
		headers: { "Content-Type": "application/json" },
		body: '{"read":true,"read_via":"open"}',
	});
});

test("a missing path parameter is an error, not a request", async () => {
	const fetch = reply(Response.json({}));
	// @ts-expect-error: the types ask for it too.
	await expect(api("get", "/api/items/{item_id}")).rejects.toThrow(
		"/api/items/{item_id}: no item_id",
	);
	expect(fetch).not.toHaveBeenCalled();
});

test("a change says when the demo refused it or the disk is full, any other failure keeps its message", () => {
	const refused = new ApiError(
		403,
		"demo_read_only",
		"Not available in the demo.",
	);
	expect(failedChange(refused, "Couldn't save the setting.")).toBe(
		"Not available in the demo.",
	);
	expect(
		failedChange(new ApiError(507, "disk_full", "The disk is full."), "x"),
	).toBe("The disk is full.");
	expect(
		failedChange(
			new ApiError(500, "unknown", "x"),
			"Couldn't save the setting.",
		),
	).toBe("Couldn't save the setting.");
});
