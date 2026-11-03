// The page's first script, added to index.html by vite.config.ts. It has no
// imports, so it runs as soon as it has loaded, while the main entry's modules
// are still downloading, and starts the requests the first screen needs, such
// as the status poll. `api()` takes them over once instead of fetching again.

/** `route` with the defined values of `query` as its query string. */
export function apiUrl(route: string, query: object = {}): string {
	const params = new URLSearchParams();
	for (const [name, value] of Object.entries(query)) {
		if (value !== null && value !== undefined) params.set(name, String(value));
	}
	const search = params.toString();
	return search ? `${route}?${search}` : route;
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
}
