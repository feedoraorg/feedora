import { describe, expect, test } from "vitest";
import { parseRoute, type Route, routeUrl } from "./router";

const routes: [string, Route][] = [
	["/", { view: "stream", itemId: null }],
	["/item/987", { view: "stream", itemId: 987 }],
	["/source/12", { view: "source", id: 12, itemId: null }],
	["/source/12/item/987", { view: "source", id: 12, itemId: 987 }],
	["/topic/3", { view: "topic", id: 3, itemId: null }],
	["/topic/3/item/4", { view: "topic", id: 3, itemId: 4 }],
	["/starred", { view: "starred", itemId: null }],
	["/starred/item/5", { view: "starred", itemId: 5 }],
	["/search?q=rust+async", { view: "search", q: "rust async", itemId: null }],
	["/search/item/6?q=rust", { view: "search", q: "rust", itemId: 6 }],
	["/audio", { view: "audio" }],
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
		"/audio/item/5",
		"/login/2",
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
