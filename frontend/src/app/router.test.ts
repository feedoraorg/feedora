// SPDX-License-Identifier: AGPL-3.0-only

import { describe, expect, test } from "vitest";
import {
	kept,
	parseRoute,
	placeOf,
	type Route,
	reachOf,
	routeUrl,
	sharedUrl,
	viewKey,
	viewMove,
} from "./router";

const routes: [string, Route][] = [
	["/", { view: "stream", itemId: null }],
	["/item/987", { view: "stream", itemId: 987 }],
	["/source/12", { view: "source", id: 12, itemId: null }],
	["/source/12/item/987", { view: "source", id: 12, itemId: 987 }],
	["/saved/5", { view: "saved", id: 5, itemId: null }],
	["/saved/5/item/9", { view: "saved", id: 5, itemId: 9 }],
	["/topic/3", { view: "topic", id: 3, itemId: null }],
	["/topic/3/item/4", { view: "topic", id: 3, itemId: 4 }],
	["/similar/3", { view: "similar", id: 3, itemId: null }],
	["/similar/3/item/4", { view: "similar", id: 3, itemId: 4 }],
	["/today", { view: "today", itemId: null }],
	["/today/item/7", { view: "today", itemId: 7 }],
	["/starred", { view: "starred", itemId: null }],
	["/starred/item/5", { view: "starred", itemId: 5 }],
	["/search?q=rust+async", { view: "search", q: "rust async", itemId: null }],
	["/search/item/6?q=rust", { view: "search", q: "rust", itemId: 6 }],
	["/highlights", { view: "highlights", q: "", itemId: null }],
	[
		"/highlights/item/6?q=kernel",
		{ view: "highlights", q: "kernel", itemId: 6 },
	],
	["/trending", { view: "trending" }],
	["/trending/4", { view: "trend", id: 4, itemId: null }],
	["/trending/4/item/9", { view: "trend", id: 4, itemId: 9 }],
	["/digests", { view: "digests", id: null }],
	["/digests/4", { view: "digests", id: 4 }],
	["/digests/pick", { view: "pick" }],
	["/sources", { view: "sources", id: null }],
	["/sources/12", { view: "sources", id: 12 }],
	["/settings", { view: "settings", section: "" }],
	["/settings#providers", { view: "settings", section: "providers" }],
	["/system", { view: "system" }],
	["/login", { view: "login", next: "/" }],
	[
		"/login?next=%2Fsource%2F12%2Fitem%2F9",
		{ view: "login", next: "/source/12/item/9" },
	],
	[
		"/login?next=%2Fsearch%3Fq%3Drust",
		{ view: "login", next: "/search?q=rust" },
	],
	["/setup", { view: "setup" }],
	["/save", { view: "save", url: null }],
	[
		"/save?url=https%3A%2F%2Ffeedora.example.com%2Fa%3Fb%3D1",
		{ view: "save", url: "https://feedora.example.com/a?b=1" },
	],
	["/sign-in", { view: "signIn", url: null }],
	["/sign-in?url=reddit.com", { view: "signIn", url: "reddit.com" }],
	[
		"/login?next=%2Fsave%3Furl%3Dhttps%253A%252F%252Ffeedora.example.com%252F",
		{ view: "login", next: "/save?url=https%3A%2F%2Ffeedora.example.com%2F" },
	],
];

describe("parseRoute", () => {
	test.each(routes)("%s", (url, route) => {
		expect(parseRoute(url)).toEqual(route);
	});

	test.each([
		["/source/12/", { view: "source", id: 12, itemId: null }],
		["/source/12/item/5/", { view: "source", id: 12, itemId: 5 }],
		["/search", { view: "search", q: "", itemId: null }],
		["/settings#%E0", { view: "settings", section: "%E0" }],
		["/starred?x=1#top", { view: "starred", itemId: null }],
	] as [string, Route][])("tolerates %s", (url, route) => {
		expect(parseRoute(url)).toEqual(route);
	});

	test.each([
		"/nope",
		"/source",
		"/source/abc",
		"/source/12/extra",
		"/starred/3",
		"/today/3",
		"/item/abc",
		"/settings/item/5",
		"/digests/item/5",
		"/trending/item/5",
		"/trend/4",
		"/login/2",
		"/save/item/5",
		"/sign-in/item/5",
		"/source/99999999999999999999",
		"/item/99999999999999999999",
		"/item/0",
		"/source/0",
	])("%s is not found", (url) => {
		expect(parseRoute(url)).toEqual({ view: "notFound" });
	});
});

describe("the return URL after login", () => {
	test.each([
		["//evil.example/source/1", "/source/1"],
		["https://evil.example/", "/"],
		["https://evil.example/starred", "/starred"],
		["javascript:alert(1)", "/"],
		["/\\evil.example", "/"],
		["/nope", "/"],
		["/login?next=/starred", "/"],
		["/setup", "/"],
		["/settings#reading", "/settings#reading"],
	])("%s leads to %s", (next, url) => {
		expect(parseRoute(`/login?${new URLSearchParams({ next })}`)).toEqual({
			view: "login",
			next: url,
		});
	});
});

describe("routeUrl", () => {
	test.each(routes)("round-trips %s", (url, route) => {
		expect(routeUrl(route)).toBe(url);
		expect(parseRoute(routeUrl(route))).toEqual(route);
	});

	test("encodes the search query", () => {
		expect(routeUrl({ view: "search", q: "a&b #c", itemId: null })).toBe(
			"/search?q=a%26b+%23c",
		);
	});

	test("sends not found home", () => {
		expect(routeUrl({ view: "notFound" })).toBe("/");
	});
});

describe("the address shared to /save", () => {
	test.each([
		// Android apps that share a link alone, and the bookmarklet.
		["https://feedora.example.com/a", null, "https://feedora.example.com/a"],
		[
			"  https://feedora.example.com/a  ",
			null,
			"https://feedora.example.com/a",
		],
		// Parentheses end many Wikipedia addresses.
		[
			"https://feedora.example.com/wiki/A_(b)",
			"Read https://feedora.example.com/other",
			"https://feedora.example.com/wiki/A_(b)",
		],
		// Apps that put the link inside the text, after the title.
		[
			null,
			"A title https://feedora.example.com/a",
			"https://feedora.example.com/a",
		],
		[
			"",
			"Look: HTTPS://feedora.example.com/a?b=1.",
			"HTTPS://feedora.example.com/a?b=1",
		],
		[
			"A title",
			"(https://feedora.example.com/a), then https://feedora.example.com/b",
			"https://feedora.example.com/a",
		],
		[
			"ftp://feedora.example.com/a",
			"and https://feedora.example.com/b!",
			"https://feedora.example.com/b",
		],
		["javascript:alert(1)", null, null],
		[null, "No link here", null],
		[null, null, null],
	])("url %j, text %j: %j", (url, text, found) => {
		expect(sharedUrl(url, text)).toBe(found);
	});

	test("comes from the query", () => {
		expect(
			parseRoute(
				`/save?${new URLSearchParams({ title: "A title", text: "A title https://feedora.example.com/a" })}`,
			),
		).toEqual({ view: "save", url: "https://feedora.example.com/a" });
	});
});

describe("viewKey", () => {
	test.each([
		["/", "/"],
		["/item/5", "/"],
		["/source/12/item/9", "/source/12"],
		["/settings#models", "/settings"],
		["/search?q=rust", "/search?q=rust"],
		["/search/item/6?q=rust", "/search?q=rust"],
		["/starred?x=1", "/starred"],
	])("%s is %s", (url, key) => {
		expect(viewKey(url)).toBe(key);
	});
});

describe("placeOf", () => {
	test("an entry the app didn't write is a view of its own at 0", () => {
		expect(placeOf(null, "/source/3")).toEqual({
			n: 0,
			views: [{ url: "/source/3", n: 0 }],
		});
		expect(placeOf({ top: 120 }, "/")).toEqual({
			n: 0,
			views: [{ url: "/", n: 0 }],
		});
	});

	test("an app entry keeps its place", () => {
		const views = [
			{ url: "/", n: 0 },
			{ url: "/starred", n: 1 },
		];
		expect(placeOf({ inApp: true, n: 2, views }, "/x")).toEqual({
			n: 2,
			views,
		});
	});
});

describe("kept", () => {
	test("keeps the views whose entries the browser still has", () => {
		const views = [
			{ url: "/", n: 0 },
			{ url: "/source/1", n: 10 },
			{ url: "/starred", n: 55 },
		];
		expect(kept({ n: 60, views }, 49)).toEqual({
			n: 60,
			views: views.slice(2),
		});
		expect(kept({ n: 60, views }, 60)).toEqual({ n: 60, views });
	});
});

describe("reachOf", () => {
	test("counts the entries behind the current one", () => {
		// Chrome renumbers its entries as it drops the oldest.
		expect(reachOf(49, 50, 50)).toBe(49);
		// Safari keeps more; the browser's length may count another site's.
		expect(reachOf(55, 56, 57)).toBe(55);
	});

	test("leaves out the entries Firefox dropped but still counts", () => {
		expect(reachOf(55, 56, 50)).toBe(49);
		// After five steps back.
		expect(reachOf(50, 56, 50)).toBe(44);
		expect(reachOf(3, 56, 50)).toBe(0);
	});
});

describe("viewMove", () => {
	const place = (n: number, ...urls: string[]) => ({
		n,
		views: urls.map((url, i) => ({ url, n: i })),
	});
	const stay = { again: [] };

	test("a new view is pushed over the page shown", () => {
		expect(viewMove(place(1, "/", "/source/1"), "/topic/7")).toEqual({
			back: 0,
			...stay,
			open: "push",
		});
		// Over an open article too: Back returns to it.
		expect(viewMove(place(2, "/", "/source/1"), "/topic/7")).toEqual({
			back: 0,
			...stay,
			open: "push",
		});
	});

	test("a view further back moves to the top, the views after it kept", () => {
		const shown = place(3, "/", "/source/1", "/topic/7", "/starred");
		expect(viewMove(shown, "/source/1")).toEqual({
			back: 3,
			again: [
				{ url: "/topic/7", n: 2 },
				{ url: "/starred", n: 3 },
			],
			open: "push",
		});
		expect(viewMove(shown, "/topic/7")).toEqual({
			back: 2,
			again: [{ url: "/starred", n: 3 }],
			open: "push",
		});
	});

	test("the first view and the view shown are gone back to", () => {
		expect(viewMove(place(2, "/", "/source/1", "/topic/7"), "/")).toEqual({
			back: 2,
			...stay,
			open: null,
		});
		// The view shown, with an article open: back to its list.
		expect(viewMove(place(2, "/", "/source/1"), "/source/1")).toEqual({
			back: 1,
			...stay,
			open: null,
		});
	});

	test("a view the browser no longer keeps is pushed as a new one", () => {
		// Browsers keep 50 entries, dropping the oldest: going back to one of
		// those would never land.
		const deep = {
			n: 60,
			views: [
				{ url: "/", n: 0 },
				{ url: "/starred", n: 1 },
			],
		};
		expect(viewMove(kept(deep, 49), "/")).toEqual({
			back: 0,
			...stay,
			open: "push",
		});
		// The view under /source/1 is gone: /source/1 is now the first view.
		const shown = place(3, "/", "/source/1", "/topic/7", "/starred");
		expect(viewMove(kept(shown, 2), "/source/1")).toEqual({
			back: 2,
			...stay,
			open: null,
		});
	});

	test("a source added over one just added takes its place", () => {
		const added = {
			n: 2,
			views: [
				{ url: "/", n: 0 },
				{ url: "/source/2", n: 1, added: true },
			],
		};
		expect(viewMove(added, "/source/3", { added: true })).toEqual({
			back: 1,
			...stay,
			open: "replace",
		});
		expect(
			viewMove(place(1, "/", "/topic/7"), "/source/3", { added: true }),
		).toEqual({
			back: 0,
			...stay,
			open: "push",
		});
	});

	test("with replace, the view takes the shown view's place", () => {
		expect(
			viewMove(place(1, "/", "/topic/7"), "/digests", { replace: true }),
		).toEqual({
			back: 0,
			...stay,
			open: "replace",
		});
	});
});
