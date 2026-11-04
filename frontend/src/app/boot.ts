// The page's first script (index.html). It has no imports, so it runs as soon
// as it has loaded, while the main entry's modules are still downloading, and
// starts the requests the first screen needs: the status poll, the first page
// of the list and an open article with the Markdown renderer. `api()` takes
// them over once instead of fetching again.
// What the list requests is defined here, so the two can't differ.

/** The views the list API serves. */
export type ListView =
	| { view: "stream" }
	| { view: "source"; id: number }
	| { view: "starred" };

type Query = Record<string, string | number | boolean | null | undefined>;

/** `route` with the defined values of `query` as its query string. */
export function apiUrl(route: string, query: object = {}): string {
	const params = new URLSearchParams();
	for (const [name, value] of Object.entries(query)) {
		if (value !== null && value !== undefined) params.set(name, String(value));
	}
	const search = params.toString();
	return search ? `${route}?${search}` : route;
}

/** The list view of an app path, with or without an open article. */
export function listViewAt(pathname: string): ListView | null {
	const match = /^(?:\/source\/(\d+)|\/(starred))?(?:\/item\/(\d+))?\/?$/.exec(
		pathname,
	);
	if (!match) return null;
	const [, source, starred, item] = match;
	if ([source, item].some((n) => n && !Number.isSafeInteger(Number(n)))) {
		return null;
	}
	if (source) return { view: "source", id: Number(source) };
	return starred ? { view: "starred" } : { view: "stream" };
}

/** The id of the article an app path opens, if any. */
export function itemAt(pathname: string): number | null {
	const id = /\/item\/(\d+)\/?$/.exec(pathname)?.[1];
	return id && Number.isSafeInteger(Number(id)) ? Number(id) : null;
}

/** The storage key of a view's Unread | All choice, remembered per device. */
export function filterKey(view: ListView): string {
	return `feedora.filter.${view.view === "source" ? `source.${view.id}` : view.view}`;
}

/** Whether the view shows only unread articles: the default, unless All was
    chosen on this device. Starred has no choice and shows every article. */
export function storedUnread(view: ListView): boolean {
	if (view.view === "starred") return false;
	try {
		return localStorage.getItem(filterKey(view)) !== "all";
	} catch {
		// Storage can be blocked by the browser.
		return true;
	}
}

/** The first list page's URL; later pages add their cursor. */
export function listQuery(view: ListView, unread: boolean): Query {
	return {
		view: view.view,
		id: view.view === "source" ? view.id : undefined,
		unread: unread || undefined,
	};
}

// Older requests are left alone: they were meant for the first screen only.
const EARLY_FOR = 10_000;
const early = new Map<string, { response: Promise<Response>; at: number }>();

/** The response of a request this script started for `url` in the last few
    seconds, once. */
export function takeEarly(url: string): Promise<Response> | undefined {
	const request = early.get(url);
	early.delete(url);
	return request && performance.now() - request.at < EARLY_FOR
		? request.response
		: undefined;
}

function start(url: string) {
	const response = fetch(url);
	// Handled when taken over; a request nothing takes over isn't an error.
	response.catch(() => {});
	early.set(url, { response, at: performance.now() });
}

// Only in the browser, where sign-in and setup need no session: tests import
// the functions above.
if (
	typeof location !== "undefined" &&
	!/^\/(login|setup)\/?$/.test(location.pathname)
) {
	start("/api/status");
	const view = listViewAt(location.pathname);
	if (view) start(apiUrl("/api/items", listQuery(view, storedUnread(view))));
	const item = itemAt(location.pathname);
	if (item !== null) {
		start(`/api/items/${item}`);
		// Its only import is `marked`.
		import("../features/reader/markdown").catch(() => {});
	}
	// The settings of Settings' sections load on demand.
	if (/^\/settings\/?$/.test(location.pathname)) {
		import("../features/settings/SettingsSections").catch(() => {});
	}
}
