// The demo build's first module (demo/main.tsx): from here on, the page's
// `/api` requests are answered from the recorded answers (answers.ts), and
// nothing reaches a server.
import { HOST, problem } from "./answers";
import { type DemoData, DemoServer } from "./server";

const realFetch = window.fetch.bind(window);

const server: Promise<DemoServer> = realFetch("/demo/answers.json").then(
	async (response) => {
		if (!response.ok) throw new Error(`answers: HTTP ${response.status}`);
		const text = (await response.text()).replaceAll(HOST, location.origin);
		return new DemoServer(JSON.parse(text) as DemoData);
	},
);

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
	const text = typeof init?.body === "string" ? init.body : null;
	let demo: DemoServer;
	try {
		demo = await server;
	} catch {
		// The answers didn't load: as when a server can't be reached.
		return problem(503, "network_error");
	}
	return demo.handle(method, url, text ? JSON.parse(text) : undefined, signal);
};

// Reading time (lib/readingTimer.ts) has nowhere to go.
const realBeacon = navigator.sendBeacon.bind(navigator);
navigator.sendBeacon = (address, data) =>
	isApi(new URL(String(address), location.href)) || realBeacon(address, data);
