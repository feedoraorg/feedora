// SPDX-License-Identifier: AGPL-3.0-only

import { afterEach, expect, test, vi } from "vitest";
import { listViewOf } from "../features/list/items";
import {
	apiUrl,
	filterKey,
	itemAt,
	listQuery,
	listViewAt,
	opensSettingsSection,
	orderKey,
	parseAppearance,
	sortKey,
	storedAppearanceText,
	storedOldest,
	storedTop,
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
		"/saved/5",
		"/saved/5/item/9",
		"/saved/99999999999999999999",
		"/starred",
		"/starred/item/3",
		"/today",
		"/today/item/3",
		"/topic/3",
		"/topic/3/item/4",
		"/trending",
		"/trending/4",
		"/trending/4/item/9",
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

test("loads the Settings sections early only where one shows at once", () => {
	// A wide screen shows the first section beside the menu.
	expect(opensSettingsSection("/settings", "", true)).toBe(true);
	expect(opensSettingsSection("/settings/", "#sources", true)).toBe(true);
	// A phone shows the menu alone, unless the URL opens a section.
	expect(opensSettingsSection("/settings", "", false)).toBe(false);
	expect(opensSettingsSection("/settings", "#", false)).toBe(false);
	expect(opensSettingsSection("/settings", "#reading", false)).toBe(true);
	// Not on other pages.
	expect(opensSettingsSection("/", "", true)).toBe(false);
	expect(opensSettingsSection("/system", "#reading", true)).toBe(false);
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

test("the first list page asks for unread articles and oldest first only when chosen", () => {
	const source = { view: "source", id: 12 } as const;
	const choice = { unread: true, top: false, oldest: false };
	expect(apiUrl("/api/items", listQuery(source, choice))).toBe(
		"/api/items?view=source&id=12&unread=true",
	);
	const stream = { view: "stream" } as const;
	expect(
		apiUrl(
			"/api/items",
			listQuery(stream, { unread: false, top: false, oldest: true }),
		),
	).toBe("/api/items?view=stream&order=oldest");
	expect(
		apiUrl(
			"/api/items",
			listQuery(stream, { unread: false, top: false, oldest: false }),
		),
	).toBe("/api/items?view=stream");
	expect(
		apiUrl(
			"/api/items",
			listQuery(stream, { unread: true, top: true, oldest: false }),
		),
	).toBe("/api/items?view=stream&unread=true&order=top");
	// Top wins over the direction, which is Latest's.
	expect(
		apiUrl(
			"/api/items",
			listQuery(stream, { unread: false, top: true, oldest: true }),
		),
	).toBe("/api/items?view=stream&order=top");
});

test("Latest is the default, Top is remembered per view", () => {
	const stored = new Map([
		["feedora.sort.source.12", "top"],
		// Kept by versions where Top was the default.
		["feedora.sort.source.13", "latest"],
		["feedora.sort.starred", "top"],
	]);
	vi.stubGlobal("localStorage", { getItem: (key: string) => stored.get(key) });
	expect(storedTop({ view: "stream" })).toBe(false);
	expect(storedTop({ view: "source", id: 12 })).toBe(true);
	expect(storedTop({ view: "source", id: 13 })).toBe(false);
	// Starred is by star time.
	expect(storedTop({ view: "starred" })).toBe(false);
	expect(sortKey({ view: "topic", id: 3 })).toBe("feedora.sort.topic.3");
});

test("Newest first is the default, Oldest first is remembered per view", () => {
	const stored = new Map([
		["feedora.order.source.12", "oldest"],
		["feedora.order.starred", "oldest"],
	]);
	vi.stubGlobal("localStorage", { getItem: (key: string) => stored.get(key) });
	expect(storedOldest({ view: "stream" })).toBe(false);
	expect(storedOldest({ view: "source", id: 12 })).toBe(true);
	expect(storedOldest({ view: "source", id: 13 })).toBe(false);
	// Starred is by star time, newest first.
	expect(storedOldest({ view: "starred" })).toBe(false);
	expect(orderKey({ view: "stream" })).toBe("feedora.order.stream");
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

test("blocked storage means Unread, newest first", () => {
	vi.stubGlobal("localStorage", {
		getItem: () => {
			throw new DOMException("blocked", "SecurityError");
		},
	});
	expect(storedUnread({ view: "stream" })).toBe(true);
	expect(storedTop({ view: "stream" })).toBe(false);
	expect(storedOldest({ view: "stream" })).toBe(false);
});

test("reads the appearance this device keeps", () => {
	expect(parseAppearance('{"theme":"dark","reader_size":"l"}')).toEqual({
		theme: "dark",
		reader_size: "l",
	});
});

test("takes the default of each missing or invalid appearance value", () => {
	const defaults = { theme: "system", reader_size: "m" };
	for (const value of [null, "", "not json", "[]", '"dark"', "{}"]) {
		expect(parseAppearance(value), String(value)).toEqual(defaults);
	}
	expect(parseAppearance('{"theme":"sepia","reader_size":"l"}')).toEqual({
		theme: "system",
		reader_size: "l",
	});
	expect(parseAppearance('{"theme":"dark","reader_size":"xl"}')).toEqual({
		theme: "dark",
		reader_size: "m",
	});
});

test("a blocked storage keeps no appearance", () => {
	vi.stubGlobal("localStorage", {
		getItem: () => {
			throw new DOMException("blocked", "SecurityError");
		},
	});
	expect(storedAppearanceText()).toBeNull();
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
