import { expect, test } from "vitest";
import { apiUrl, takeEarly } from "./boot";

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

test("nothing was started outside the browser", () => {
	expect(takeEarly("/api/status")).toBeUndefined();
});
