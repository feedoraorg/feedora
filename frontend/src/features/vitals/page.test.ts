import { expect, test } from "vitest";
import { parseRoute } from "../../app/router";
import { pageOf } from "./page";

test("names the page type of each route", () => {
	const pages = Object.fromEntries(
		[
			"/",
			"/source/2",
			"/topic/3",
			"/starred",
			"/item/7",
			"/starred/item/7",
			"/search?q=rust",
			"/search/item/7?q=rust",
			"/settings#reading",
			"/system",
			"/audio",
			"/login",
			"/setup",
			"/nowhere",
		].map((url) => [url, pageOf(parseRoute(url))]),
	);
	expect(pages).toEqual({
		"/": "list",
		"/source/2": "list",
		"/topic/3": "list",
		"/starred": "list",
		"/item/7": "article",
		"/starred/item/7": "article",
		"/search?q=rust": "search",
		"/search/item/7?q=rust": "article",
		"/settings#reading": "settings",
		"/system": "system",
		"/audio": "audio",
		"/login": null,
		"/setup": null,
		"/nowhere": null,
	});
});
