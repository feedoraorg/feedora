// SPDX-License-Identifier: AGPL-3.0-only

import { QueryClient } from "@tanstack/react-query";
import { afterEach, describe, expect, test, vi } from "vitest";
import { ApiError } from "../../lib/api";
import { formatWait, isSignedOut, signedIn, toSignIn } from "./signIn";

test.each([
	[1, "1 second"],
	[59, "59 seconds"],
	[60, "1 minute"],
	[61, "2 minutes"],
	[300, "5 minutes"],
])("a wait of %i s reads %s", (seconds, text) => {
	expect(formatWait(seconds, "en")).toBe(text);
});

test.each([
	[new ApiError(401, "not_signed_in", ""), true],
	[new ApiError(401, "setup_required", ""), true],
	// A refused sign-in is the form's to show.
	[new ApiError(401, "login_failed", ""), false],
	[new ApiError(403, "origin_refused", ""), false],
	[new Error("not_signed_in"), false],
])("%o is signed out: %s", (error, expected) => {
	expect(isSignedOut(error)).toBe(expected);
});

describe("toSignIn and signedIn", () => {
	let replaced: string[];

	function at(url: string) {
		const { pathname, search, hash } = new URL(url, "http://localhost");
		vi.stubGlobal("location", { pathname, search, hash });
		replaced = [];
		vi.stubGlobal("history", {
			state: null,
			pushState: () => {
				throw new Error("pushed instead of replaced");
			},
			replaceState: (_: unknown, __: string, to: string) => replaced.push(to),
		});
	}

	afterEach(() => vi.unstubAllGlobals());

	test("an ended session opens sign-in in place, to return here", () => {
		at("/source/3/item/9?x=1");
		toSignIn(new ApiError(401, "not_signed_in", ""));
		expect(replaced).toEqual(["/login?next=%2Fsource%2F3%2Fitem%2F9"]);
	});

	test("no account opens setup", () => {
		at("/starred");
		toSignIn(new ApiError(401, "setup_required", ""));
		expect(replaced).toEqual(["/setup"]);
	});

	test.each(["/login?next=%2Fstarred", "/setup"])(
		"on %s it stays put",
		(url) => {
			at(url);
			toSignIn(new ApiError(401, "not_signed_in", ""));
			toSignIn(new ApiError(401, "setup_required", ""));
			expect(replaced).toEqual([]);
		},
	);

	test("other failures don't move", () => {
		at("/starred");
		toSignIn(new ApiError(401, "login_failed", ""));
		toSignIn(new ApiError(500, "internal_error", ""));
		expect(replaced).toEqual([]);
	});

	test("signing in drops what was loaded and opens the page in place", () => {
		at("/login?next=%2Fstarred");
		const queryClient = new QueryClient();
		queryClient.setQueryData(["status"], { unread: 1 });
		signedIn(queryClient, "/starred");
		expect(queryClient.getQueryCache().getAll()).toEqual([]);
		expect(replaced).toEqual(["/starred"]);
	});
});
