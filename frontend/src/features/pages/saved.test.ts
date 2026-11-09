import { describe, expect, test } from "vitest";
import { parseRoute } from "../../app/router";
import { bookmarklet } from "./saved";

/** Runs the bookmarklet on the page at `href`; the URL it opens. */
function run(code: string, href: string): string {
	const opened: string[] = [];
	const body = decodeURIComponent(code.replace(/^javascript:/, ""));
	new Function("window", "location", body)(
		{ open: (url: string) => opened.push(url) },
		{ href },
	);
	expect(opened).toHaveLength(1);
	return opened[0] ?? "";
}

describe("the Save to Feedora bookmarklet", () => {
	test("opens this Feedora's save page with the page's address", () => {
		// As location.href gives it: encoded.
		const page = "https://feedora.example.com/a%20b?c=1&d=%C3%A9#e";
		const opened = run(bookmarklet("https://reader.example.com"), page);
		const url = new URL(opened);
		expect(url.origin).toBe("https://reader.example.com");
		expect(parseRoute(url.pathname + url.search)).toEqual({
			view: "save",
			url: page,
		});
	});

	test("is one line without spaces, as bookmark addresses need", () => {
		expect(bookmarklet("https://reader.example.com")).toMatch(
			/^javascript:\S+$/,
		);
	});
});
