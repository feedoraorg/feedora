import { describe, expect, test } from "vitest";
import {
	parseRoute,
	type Route,
	routeUrl,
	sharedUrl,
	stackOf,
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
	["/starred", { view: "starred", itemId: null }],
	["/starred/item/5", { view: "starred", itemId: 5 }],
	["/search?q=rust+async", { view: "search", q: "rust async", itemId: null }],
	["/search/item/6?q=rust", { view: "search", q: "rust", itemId: 6 }],
	["/digests", { view: "digests", id: null }],
	["/digests/4", { view: "digests", id: 4 }],
	["/digests/pick", { view: "pick" }],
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
		"/item/abc",
		"/settings/item/5",
		"/digests/item/5",
		"/login/2",
		"/save/item/5",
		"/sign-in/item/5",
		"/source/99999999999999999999",
		"/item/99999999999999999999",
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

describe("stackOf", () => {
	test("an entry the app didn't write is a view of its own", () => {
		expect(stackOf(null, true)).toEqual({
			depth: 0,
			home: true,
			overHome: false,
		});
		expect(stackOf({ top: 120 }, false)).toEqual({
			depth: 0,
			home: false,
			overHome: false,
		});
	});

	test("an app entry keeps its place", () => {
		expect(stackOf({ inApp: true, depth: 2, overHome: true }, true)).toEqual({
			depth: 2,
			home: false,
			overHome: true,
		});
	});
});

describe("viewMove", () => {
	const at = (depth: number, home: boolean, overHome = false) => ({
		depth,
		home,
		overHome,
	});

	test("a view opens over Stream, after going back to it", () => {
		expect(viewMove(at(0, true), false)).toEqual({ back: 0, open: "push" });
		expect(viewMove(at(2, true), false)).toEqual({ back: 2, open: "push" });
	});

	test("a view replaces another view and what was opened over it", () => {
		expect(viewMove(at(0, false, true), false)).toEqual({
			back: 0,
			open: "replace",
		});
		expect(viewMove(at(3, false, true), false)).toEqual({
			back: 3,
			open: "replace",
		});
	});

	test("Stream is the entry under a view opened over it", () => {
		expect(viewMove(at(0, false, true), true)).toEqual({
			back: 1,
			open: null,
		});
		expect(viewMove(at(2, false, true), true)).toEqual({
			back: 3,
			open: null,
		});
		expect(viewMove(at(1, true), true)).toEqual({ back: 1, open: "replace" });
	});

	test("with no Stream under it, Stream takes the view's place", () => {
		expect(viewMove(at(1, false), true)).toEqual({ back: 1, open: "replace" });
	});
});
