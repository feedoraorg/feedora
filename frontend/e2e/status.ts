import { readFileSync } from "node:fs";
import type { Page } from "@playwright/test";

// The version the app was built with (vite.config.ts reads the same file).
export const VERSION =
	/^version = "([^"]+)"$/m.exec(
		readFileSync(
			new URL("../../backend/pyproject.toml", import.meta.url),
			"utf8",
		),
	)?.[1] ?? "";

/** Answers the status poll, which needs a session the tests don't have yet. */
export async function serveStatus(page: Page, version = VERSION) {
	await page.route("/api/status", (route) =>
		route.fulfill({ json: { version, time_zone: "UTC" } }),
	);
}
