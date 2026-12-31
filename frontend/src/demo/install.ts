// SPDX-License-Identifier: AGPL-3.0-only

// The demo build's first module (demo/main.tsx): from here on, the page's
// `/api` requests are answered from the recorded answers (answers.ts), and
// nothing but signing in and out reaches a server.
import { atVisit, problem, withOrigin } from "./answers";
import { stopInventedLinks } from "./links";
import { type DemoData, DemoServer } from "./server";

/** This tab's storage, unless the browser blocks it. */
function tabStorage(): Storage | undefined {
	try {
		return sessionStorage;
	} catch {
		return undefined;
	}
}

const realFetch = window.fetch.bind(window);

/** The recorded answers, or null until the visitor has signed in: the demo's
    host keeps them behind its sign-in (demo-functions/gate.ts). */
async function load(): Promise<DemoServer | null> {
	const response = await realFetch("/demo/answers.json");
	if (response.status === 401) return null;
	if (!response.ok) throw new Error(`answers: HTTP ${response.status}`);
	const text = withOrigin(await response.text(), location.origin);
	const fresh = atVisit(text, new Date());
	return new DemoServer(JSON.parse(fresh) as DemoData, tabStorage());
}

let server = load();
// Handled when a request needs it.
server.catch(() => {});

stopInventedLinks();

// Signing in and out are the host's to answer.
const SESSION = new Set([
	"/api/auth/login",
	"/api/auth/logout",
	"/api/auth/logout-all",
]);

function isApi(url: URL): boolean {
	return url.origin === location.origin && url.pathname.startsWith("/api/");
}

window.fetch = async (input, init) => {
	const request = input instanceof Request ? input : null;
	const url = new URL(request?.url ?? String(input), location.href);
	if (!isApi(url)) return realFetch(input, init);
	const signal = init?.signal ?? request?.signal ?? undefined;
	signal?.throwIfAborted();
	const method = init?.method ?? request?.method ?? "GET";
	if (method.toUpperCase() === "POST" && SESSION.has(url.pathname)) {
		const response = await realFetch(input, init);
		if (response.ok) {
			server = load();
			server.catch(() => {});
		}
		return response;
	}
	const text = typeof init?.body === "string" ? init.body : null;
	let demo: DemoServer | null;
	try {
		demo = await server;
	} catch {
		// The answers didn't load: as when a server can't be reached.
		return problem(503, "network_error");
	}
	if (!demo) return problem(401, "not_signed_in");
	return demo.handle(method, url, text ? JSON.parse(text) : undefined, signal);
};

// Reading time (lib/readingTimer.ts) has nowhere to go.
const realBeacon = navigator.sendBeacon.bind(navigator);
navigator.sendBeacon = (address, data) =>
	isApi(new URL(String(address), location.href)) || realBeacon(address, data);
