// SPDX-License-Identifier: AGPL-3.0-only

import { readFileSync } from "node:fs";
import type { Page } from "@playwright/test";
import { packageVersion } from "../scripts/version";
import type {
	ItemPage,
	Rule,
	Settings,
	Source,
	Status,
} from "../src/lib/apiTypes";

// The version the app was built with, as vite.config.ts converts it.
export const VERSION = packageVersion(
	/^version = "([^"]+)"$/m.exec(
		readFileSync(
			new URL("../../backend/pyproject.toml", import.meta.url),
			"utf8",
		),
	)?.[1] ?? "",
);

/** A status poll answer with no articles, `fields` replaced. */
export function status(fields: Partial<Status> = {}): Status {
	return {
		version: VERSION,
		time_zone: "UTC",
		time_zone_from_env: false,
		unread: {
			stream: 0,
			today: 0,
			sources: [],
			saved: [],
			topics: [],
			categories: [],
			trends: [],
		},
		starred: 0,
		picked: 0,
		highlights: 0,
		unread_digests: 0,
		trending: 0,
		newest: null,
		new: null,
		jobs: [],
		secret_changed_at: null,
		embedding_model_changed: false,
		low_disk_free: null,
		// No text model: the Suggest topics row stays hidden.
		topic_suggestions: null,
		// No browser container: nothing of it shows.
		browser: "absent",
		writing_digest: null,
		...fields,
	};
}

/** The status poll, with or without `since`. */
export function isStatus(url: URL): boolean {
	return url.pathname === "/api/status";
}

export const EMPTY_PAGE: ItemPage = {
	items: [],
	next_cursor: null,
	newest: null,
};

/** Every setting at its default. */
export const DEFAULT_SETTINGS: Settings = {
	fetch_interval_minutes: 30,
	keep_text_days: 0,
	audio_keep_days: 30,
	use_reading_activity: true,
	interface_language: "auto",
	region: "auto",
	hour_cycle: "auto",
	ai_output_language: "interface",
	summary_detail: "short",
	automatic_summaries_per_day: 50,
	topic_suggestions_auto: false,
	article_pictures: false,
	site_fixes: true,
	time_zone: null,
	// The language Automatic chooses in the tests' en-US browser.
	automatic_language: "en",
	devices_reset_at: null,
};

/** The rule a new database starts with. */
export const DEFAULT_RULE: Rule = {
	id: 1,
	kind: "max_age",
	params: { days: 14 },
	scope: { kinds: [], sources: [] },
	enabled: true,
	hidden: 0,
};

/** Answers the status poll, the sources, no saved searches, topics or
    categories, the settings (the defaults), the
    filter rules (the default one) with no hidden article, and the article list
    (empty unless given), which need a session the tests don't
    have. Any other API request finds nothing: the server, which has no
    account, would answer `setup_required` and the app would open setup.
    Routes added later take precedence, so call it first. */
export async function serveStatus(
	page: Page,
	fields: Partial<Status> = {},
	sources: Source[] = [],
	items: ItemPage = EMPTY_PAGE,
) {
	await page.route("/api/**", (route) =>
		route.fulfill({
			status: 404,
			contentType: "application/problem+json",
			json: { code: "not_found", detail: "Not Found" },
		}),
	);
	await page.route(isStatus, (route) =>
		route.fulfill({ json: status(fields) }),
	);
	await page.route("/api/sources", (route) => route.fulfill({ json: sources }));
	await page.route("/api/saved-searches", (route) =>
		route.fulfill({ json: [] }),
	);
	await page.route("/api/topics", (route) => route.fulfill({ json: [] }));
	await page.route("/api/categories", (route) => route.fulfill({ json: [] }));
	await page.route("/api/list-feeds", (route) => route.fulfill({ json: [] }));
	// The Add source form asks for an analysis under way.
	await page.route("/api/sources/discover", (route) =>
		route.fulfill({ json: { proposal: null, sent_to: null } }),
	);
	await page.route("/api/settings", (route) =>
		route.fulfill({ json: DEFAULT_SETTINGS }),
	);
	await page.route("/api/filters", (route) =>
		route.fulfill({ json: [DEFAULT_RULE] }),
	);
	await page.route(
		(url) => url.pathname === "/api/filters/hidden",
		(route) => route.fulfill({ json: { items: [], next_cursor: null } }),
	);
	await page.route(
		(url) => url.pathname === "/api/items",
		(route) => route.fulfill({ json: items }),
	);
}
