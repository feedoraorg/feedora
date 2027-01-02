// SPDX-License-Identifier: AGPL-3.0-only

// The page's first script (index.html). It has no imports, so it runs as soon
// as it has loaded, while the main entry's modules are still downloading, and
// starts the requests the first screen needs: the status poll, the first page
// of the list and an open article with the Markdown renderer. `api()` takes
// them over once instead of fetching again.
// What the list requests is defined here, so the two can't differ. It also
// applies this device's theme and reader size before the first paint.

/** The views the list API serves. */
export type ListView =
	| { view: "stream" }
	/** The Stream's articles published today (product §5). */
	| { view: "today" }
	| { view: "source"; id: number }
	| { view: "saved"; id: number }
	| { view: "topic"; id: number }
	| { view: "category"; id: number }
	/** A trend's articles, at `/trending/:id`. */
	| { view: "trend"; id: number }
	| { view: "starred" }
	| { view: "picked" };

/** Starred and Picked: the user's own marks, by when each was made, with no
    unread, sort or order choice. */
export function isMarkView(view: ListView): view is {
	view: "starred" | "picked";
} {
	return view.view === "starred" || view.view === "picked";
}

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
	const match =
		/^(?:\/(source|saved|topic|category|trending)\/(\d+)|\/(today|starred|picked))?(?:\/item\/(\d+))?\/?$/.exec(
			pathname,
		);
	if (!match) return null;
	const [, kind, id, mark, item] = match;
	if ([id, item].some((n) => n && !Number.isSafeInteger(Number(n)))) {
		return null;
	}
	if (
		kind === "source" ||
		kind === "saved" ||
		kind === "topic" ||
		kind === "category"
	)
		return { view: kind, id: Number(id) };
	if (kind === "trending") return { view: "trend", id: Number(id) };
	return mark === "today" || mark === "starred" || mark === "picked"
		? { view: mark }
		: { view: "stream" };
}

/** The id of the article an app path opens, if any. */
export function itemAt(pathname: string): number | null {
	const id = /\/item\/(\d+)\/?$/.exec(pathname)?.[1];
	return id && Number.isSafeInteger(Number(id)) ? Number(id) : null;
}

/** A list's choices, remembered per view and device: Unread | All, Most
    relevant | Newest | Oldest. */
export type ListChoice = { unread: boolean; top: boolean; oldest: boolean };

function viewKey(view: ListView): string {
	return "id" in view ? `${view.view}.${view.id}` : view.view;
}

/** The storage key of a view's Unread | All choice. */
export function filterKey(view: ListView): string {
	return `feedora.filter.${viewKey(view)}`;
}

/** The storage key of a view's Top | Latest choice. */
export function sortKey(view: ListView): string {
	return `feedora.sort.${viewKey(view)}`;
}

/** The storage key of a view's Newest first | Oldest first choice. */
export function orderKey(view: ListView): string {
	return `feedora.order.${viewKey(view)}`;
}

function stored(key: string): string | null {
	try {
		return localStorage.getItem(key);
	} catch {
		// Storage can be blocked by the browser.
		return null;
	}
}

/** Whether the view shows only unread articles: the default, unless All was
    chosen on this device. Starred has no choice and shows every article. */
export function storedUnread(view: ListView): boolean {
	return !isMarkView(view) && stored(filterKey(view)) !== "all";
}

/** Whether the view lists by Top (Most relevant): only once chosen on this
    device, Newest being the default ("latest", kept by older versions, is
    Newest too). Starred, by star time, has no choice. */
export function storedTop(view: ListView): boolean {
	return !isMarkView(view) && stored(sortKey(view)) === "top";
}

/** Whether Latest lists the oldest first: only once chosen on this device.
    Starred, by star time, has no choice. */
export function storedOldest(view: ListView): boolean {
	return !isMarkView(view) && stored(orderKey(view)) === "oldest";
}

/** The first list page's URL; later pages add their cursor. */
export function listQuery(
	view: ListView,
	{ unread, top, oldest }: ListChoice,
): Query {
	return {
		view: view.view,
		id: "id" in view ? view.id : undefined,
		unread: unread || undefined,
		order: top ? "top" : oldest ? "oldest" : undefined,
	};
}

const THEMES = ["system", "light", "dark"] as const;
const READER_SIZES = ["s", "m", "l"] as const;

/** This device's theme and reader text size (architecture §6): the server
    never reads them, so only the device keeps them. */
export type Appearance = {
	theme: (typeof THEMES)[number];
	reader_size: (typeof READER_SIZES)[number];
};

/** The storage key of this device's appearance. */
export const APPEARANCE_KEY = "feedora.appearance";

/** System, and the middle size. */
const DEFAULT_APPEARANCE: Appearance = {
	theme: "system",
	reader_size: "m",
};

/** Pins the theme (tokens.css) unless it follows the system, with the
    browser's toolbar color (index.html), and sets the reader's text size. */
export function applyAppearance({ theme, reader_size }: Appearance) {
	const root = document.documentElement;
	if (theme === "system") delete root.dataset.theme;
	else root.dataset.theme = theme;
	root.dataset.readerSize = reader_size;
	for (const meta of document.querySelectorAll<HTMLMetaElement>(
		'meta[name="theme-color"][data-scheme]',
	)) {
		const scheme = meta.dataset.scheme;
		meta.media =
			theme === "system"
				? `(prefers-color-scheme: ${scheme})`
				: theme === scheme
					? "all"
					: "not all";
	}
}

/** The appearance kept as `stored`: each valid value, else its default. */
export function parseAppearance(stored: string | null): Appearance {
	let kept: unknown;
	try {
		kept = JSON.parse(stored ?? "null");
	} catch {
		kept = null;
	}
	const { theme, reader_size } =
		typeof kept === "object" && kept !== null
			? (kept as Record<string, unknown>)
			: {};
	return {
		theme: THEMES.find((one) => one === theme) ?? DEFAULT_APPEARANCE.theme,
		reader_size:
			READER_SIZES.find((one) => one === reader_size) ??
			DEFAULT_APPEARANCE.reader_size,
	};
}

/** The appearance kept on this device, as stored. */
export function storedAppearanceText(): string | null {
	try {
		return localStorage.getItem(APPEARANCE_KEY);
	} catch {
		// Storage can be blocked by the browser: then it holds nothing.
		return null;
	}
}

/** Applies the appearance and keeps it on this device; false when the
    browser blocks storage, so it lasts until a reload. */
export function keepAppearance(appearance: Appearance): boolean {
	applyAppearance(appearance);
	try {
		localStorage.setItem(APPEARANCE_KEY, JSON.stringify(appearance));
		return true;
	} catch {
		return false;
	}
}

// The width from which Settings shows a section beside its menu, as in
// Settings.module.css.
const SIDE_BY_SIDE = "(width >= 768px)";

/** Whether Settings opens on a section: a wide screen shows the first one
    beside the menu, a phone the menu alone unless the URL's hash names one.
    The menu alone doesn't need the sections' code. */
export function opensSettingsSection(
	pathname: string,
	hash: string,
	isWide: boolean,
): boolean {
	return /^\/settings\/?$/.test(pathname) && (isWide || hash.length > 1);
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

/** Forgets the requests started for the first screen, as once signed in:
    they were made without the session. */
export function dropEarly() {
	early.clear();
}

// A phone that changes network can leave a request hanging for minutes.
const QUICK_MS = 30_000;

/** Aborts after `ms`, or with `signal`: for a small request that others
    wait for. */
export function quickSignal(signal?: AbortSignal, ms = QUICK_MS): AbortSignal {
	const controller = new AbortController();
	const abort = () => controller.abort();
	setTimeout(abort, ms);
	if (signal?.aborted) abort();
	signal?.addEventListener("abort", abort, { once: true });
	return controller.signal;
}

function start(url: string, signal?: AbortSignal) {
	const response = fetch(url, { signal });
	// Handled when taken over; a request nothing takes over isn't an error.
	response.catch(() => {});
	early.set(url, { response, at: performance.now() });
}

// Only in the browser: tests import the functions above.
if (typeof location !== "undefined") {
	applyAppearance(parseAppearance(storedAppearanceText()));
}

// Sign-in and setup need no session. The demo build answers every request
// from its recordings, which load after this script (demo/install.ts).
if (
	import.meta.env.MODE !== "demo" &&
	typeof location !== "undefined" &&
	!/^\/(login|setup)\/?$/.test(location.pathname)
) {
	// Its limit is its own: whoever takes it over can't stop it.
	start("/api/status", quickSignal());
	start("/api/settings");
	const view = listViewAt(location.pathname);
	if (view) {
		const choice = {
			unread: storedUnread(view),
			top: storedTop(view),
			oldest: storedOldest(view),
		};
		start(apiUrl("/api/items", listQuery(view, choice)));
	}
	const item = itemAt(location.pathname);
	if (item !== null) {
		start(`/api/items/${item}`);
		// Its only import is `marked`.
		import("../features/reader/markdown").catch(() => {});
	}
	// The settings of Settings' sections load on demand: here only when one
	// shows at once.
	const isWide = matchMedia(SIDE_BY_SIDE).matches;
	if (opensSettingsSection(location.pathname, location.hash, isWide)) {
		import("../features/settings/SettingsSections").catch(() => {});
	}
}
