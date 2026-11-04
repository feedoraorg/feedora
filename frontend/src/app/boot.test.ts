import { afterEach, expect, test, vi } from "vitest";
import { listViewOf } from "../features/list/items";
import {
	APPEARANCE_KEY,
	apiUrl,
	filterKey,
	itemAt,
	listQuery,
	listViewAt,
	storedAppearance,
	storedUnread,
	takeEarly,
} from "./boot";
import { parseRoute } from "./router";

afterEach(() => {
	vi.unstubAllGlobals();
});

test("finds the same list view as the router", () => {
	const paths = [
		"/",
		"/item/987",
		"/source/12",
		"/source/12/item/987",
		"/starred",
		"/starred/item/3",
		"/topic/3",
		"/search",
		"/settings",
		"/login",
		"/source/99999999999999999999",
		"/item/99999999999999999999",
		"/nope",
	];
	for (const path of paths) {
		const route = parseRoute(path);
		const view = "itemId" in route ? listViewOf(route) : null;
		expect(listViewAt(path), path).toEqual(view);
	}
});

test("builds the query string from the defined values", () => {
	expect(apiUrl("/api/status")).toBe("/api/status");
	expect(apiUrl("/api/status", { since: null })).toBe("/api/status");
	expect(
		apiUrl("/api/items", {
			view: "source",
			id: 12,
			unread: true,
			cursor: "a=",
		}),
	).toBe("/api/items?view=source&id=12&unread=true&cursor=a%3D");
});

test("the first list page asks for unread articles only when chosen", () => {
	const source = { view: "source", id: 12 } as const;
	expect(apiUrl("/api/items", listQuery(source, true))).toBe(
		"/api/items?view=source&id=12&unread=true",
	);
	expect(apiUrl("/api/items", listQuery({ view: "stream" }, false))).toBe(
		"/api/items?view=stream",
	);
});

test("Unread is the default, All is remembered per view", () => {
	const stored = new Map([["feedora.filter.source.12", "all"]]);
	vi.stubGlobal("localStorage", { getItem: (key: string) => stored.get(key) });
	expect(storedUnread({ view: "stream" })).toBe(true);
	expect(storedUnread({ view: "source", id: 12 })).toBe(false);
	expect(storedUnread({ view: "source", id: 13 })).toBe(true);
	expect(storedUnread({ view: "starred" })).toBe(false);
	expect(filterKey({ view: "stream" })).toBe("feedora.filter.stream");
});

test("blocked storage means Unread", () => {
	vi.stubGlobal("localStorage", {
		getItem: () => {
			throw new DOMException("blocked", "SecurityError");
		},
	});
	expect(storedUnread({ view: "stream" })).toBe(true);
});

function storing(value: string | null) {
	vi.stubGlobal("localStorage", {
		getItem: (key: string) => (key === APPEARANCE_KEY ? value : null),
	});
}

test("reads the appearance this device last saw", () => {
	storing('{"theme":"dark","reader_size":"l"}');
	expect(storedAppearance()).toEqual({ theme: "dark", reader_size: "l" });
});

test("ignores a missing, invalid or blocked stored appearance", () => {
	for (const value of [
		null,
		"",
		"not json",
		"[]",
		'"dark"',
		'{"theme":"sepia","reader_size":"m"}',
		'{"theme":"dark","reader_size":"xl"}',
		'{"theme":"dark"}',
	]) {
		storing(value);
		expect(storedAppearance(), String(value)).toBeNull();
	}
	vi.stubGlobal("localStorage", {
		getItem: () => {
			throw new DOMException("blocked", "SecurityError");
		},
	});
	expect(storedAppearance()).toBeNull();
});

test("nothing was started outside the browser", () => {
	expect(takeEarly("/api/status")).toBeUndefined();
});

test("finds the article an app path opens", () => {
	expect(itemAt("/item/12")).toBe(12);
	expect(itemAt("/source/3/item/12/")).toBe(12);
	expect(itemAt("/search/item/7")).toBe(7);
	expect(itemAt("/")).toBeNull();
	expect(itemAt("/source/3")).toBeNull();
	expect(itemAt("/item/99999999999999999999")).toBeNull();
});
