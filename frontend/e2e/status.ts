import { readFileSync } from "node:fs";
import type { Page } from "@playwright/test";
import type { Source, Status } from "../src/lib/apiTypes";

// The version the app was built with (vite.config.ts reads the same file).
export const VERSION =
	/^version = "([^"]+)"$/m.exec(
		readFileSync(
			new URL("../../backend/pyproject.toml", import.meta.url),
			"utf8",
		),
	)?.[1] ?? "";

/** A status poll answer with no articles, `fields` replaced. */
export function status(fields: Partial<Status> = {}): Status {
	return {
		version: VERSION,
		time_zone: "UTC",
		unread: { stream: 0, sources: [] },
		starred: 0,
		newest: null,
		new: null,
		jobs: [],
		...fields,
	};
}

/** Answers the status poll and the sources list, which need a session the
    tests don't have yet. */
export async function serveStatus(
	page: Page,
	fields: Partial<Status> = {},
	sources: Source[] = [],
) {
	await page.route("/api/status", (route) =>
		route.fulfill({ json: status(fields) }),
	);
	await page.route("/api/sources", (route) => route.fulfill({ json: sources }));
}
