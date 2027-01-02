// SPDX-License-Identifier: AGPL-3.0-only

// The service worker: it keeps the app's own files, so that Feedora opens
// without the network or its server. Of the API, it answers only for the
// pictures the library keeps (library.ts).
//
// scripts/serviceWorker.ts builds it as /sw.js, a classic script, so it
// imports nothing.

/** What the build adds: see scripts/serviceWorker.ts. */
declare const FEEDORA_BUILD: {
	/** Changes with any file of the build. */
	id: string;
	/** The script index.html starts the app with. */
	entry: string;
	/** The files kept from the start. */
	files: string[];
	/** The languages' catalogs and the lists of their fonts, kept once used. */
	languages: string[];
};

// The parts of a worker's types this one uses: TypeScript's own (lib
// "webworker") can't be loaded next to the page's (lib "dom").
type WorkerEvent = Event & { waitUntil(done: Promise<unknown>): void };
type WorkerFetchEvent = WorkerEvent & {
	request: Request;
	respondWith(response: Promise<Response>): void;
};
type Scope = {
	clients: { claim(): Promise<void> };
	skipWaiting(): Promise<void>;
	addEventListener(
		type: "install" | "activate",
		listener: (event: WorkerEvent) => void,
	): void;
	addEventListener(
		type: "fetch",
		listener: (event: WorkerFetchEvent) => void,
	): void;
};
const worker = self as unknown as Scope;

const PREFIX = "feedora-app-";
const CACHE = PREFIX + FEEDORA_BUILD.id;
const PAGE = "/index.html";
const PICTURES = "feedora-pictures";
// How long a page waits for the server before the kept one shows.
const PATIENCE = 2000;
// A reverse proxy answers so while Feedora is down or restarting.
const DOWN = [502, 503, 504];

// The server varies its answers by their compression, which tells none apart.
const ANY = { ignoreVary: true };

/** The kept files of every version, oldest first. */
async function versions(): Promise<string[]> {
	return (await caches.keys()).filter((name) => name.startsWith(PREFIX));
}

const pathOf = (request: Request) => new URL(request.url).pathname;
/** A file's name without its content's hash, such as "/assets/fr.js". */
const stem = (path: string) => path.replace(/-[\w-]{8}\.(js|css)$/, ".$1");

/** Keeps this version's files, all or none. */
async function install() {
	// The server may be a newer version by now, or a proxy may answer with its
	// own sign-in page: neither fits these files.
	const page = await fetch("/", { cache: "no-store" });
	const isOurs =
		page.ok &&
		!page.redirected &&
		(await page.clone().text()).includes(FEEDORA_BUILD.entry);
	if (!isOurs) throw new Error("not this version's page");
	const files = new Set(FEEDORA_BUILD.files);
	const fonts = new Map<string, Response>();
	// What was used in the version before, and would be missing offline.
	for (const name of await versions()) {
		if (name === CACHE) continue;
		const cache = await caches.open(name);
		for (const request of await cache.keys()) {
			const path = pathOf(request);
			const renamed = FEEDORA_BUILD.languages.find(
				(file) => stem(file) === stem(path),
			);
			if (renamed) files.add(renamed);
			else if (path.endsWith(".woff2") && !files.has(path)) {
				const font = await cache.match(request);
				if (font) fonts.set(path, font);
			}
		}
	}
	try {
		const cache = await caches.open(CACHE);
		// The browser's own cache has most of them: they never change.
		await cache.addAll([...files]);
		for (const [path, font] of fonts) await cache.put(path, font);
		await cache.put(PAGE, page);
	} catch (error) {
		await caches.delete(CACHE);
		throw error;
	}
	await worker.skipWaiting();
}

async function activate() {
	// The version before stays, for a page still open on it.
	const others = (await versions()).filter((name) => name !== CACHE);
	await Promise.all(others.slice(0, -1).map((name) => caches.delete(name)));
	await worker.clients.claim();
}

/** The server's page, so that an upgrade shows at once, or the kept one when
    it can't answer, or not soon. */
async function openPage(event: WorkerFetchEvent): Promise<Response> {
	// Without navigation preload, which would ask a little sooner: Firefox then
	// shows its own error page when the request fails.
	const answer = fetch(event.request);
	// Too late, it still runs to its end, quietly.
	event.waitUntil(answer.catch(() => {}));
	const timeout = new Promise<null>((resolve) =>
		setTimeout(resolve, PATIENCE, null),
	);
	const response = await Promise.race([answer, timeout]).catch(() => null);
	if (response && !DOWN.includes(response.status)) return response;
	const kept = await caches.match(PAGE, { ...ANY, cacheName: CACHE });
	return kept ?? response ?? answer;
}

/** A file of the build, whose name says its content: the kept one first. */
async function openFile(event: WorkerFetchEvent): Promise<Response> {
	const { url } = event.request;
	const kept = await caches.match(url, ANY);
	if (kept) return kept;
	const response = await fetch(event.request);
	// Not a proxy's sign-in page in its place.
	const isPage = response.headers.get("Content-Type")?.startsWith("text/html");
	if (response.ok && !isPage) {
		const copy = response.clone();
		const keep = async () => {
			// Gone once offline reading is turned off (keepUp.ts), while this
			// worker still serves the page.
			if (await caches.has(CACHE))
				await (await caches.open(CACHE)).put(url, copy);
		};
		// On a full disk, it isn't kept.
		event.waitUntil(keep().catch(() => {}));
	}
	return response;
}

/** A list picture or a source's icon, if the library has it (library.ts). */
async function openPicture(event: WorkerFetchEvent): Promise<Response> {
	const kept = await caches.match(event.request.url, {
		...ANY,
		cacheName: PICTURES,
	});
	return kept ?? fetch(event.request);
}

worker.addEventListener("install", (event) => event.waitUntil(install()));
worker.addEventListener("activate", (event) => event.waitUntil(activate()));
worker.addEventListener("fetch", (event) => {
	const { request } = event;
	const url = new URL(request.url);
	if (request.method !== "GET" || url.origin !== location.origin) return;
	if (request.mode === "navigate") {
		// Not a page of the app: a download, a published feed, licenses.txt.
		if (/^\/(api|feeds)\/|^\/healthz$|\.[^/]*$/.test(url.pathname)) return;
		event.respondWith(openPage(event));
	} else if (
		url.pathname.startsWith("/assets/") ||
		FEEDORA_BUILD.files.includes(url.pathname)
	) {
		event.respondWith(openFile(event));
	} else if (
		/^\/api\/(items\/\d+\/picture|sources\/\d+\/icon)$/.test(url.pathname)
	) {
		event.respondWith(openPicture(event));
	}
});
