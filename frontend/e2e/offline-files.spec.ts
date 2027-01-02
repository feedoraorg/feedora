// SPDX-License-Identifier: AGPL-3.0-only

import { existsSync, readFileSync } from "node:fs";
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { extname, join } from "node:path";
import { expect, type Page, test } from "@playwright/test";
import { serveStatus } from "./status";

// The service worker (features/offline/worker.ts) opens the app when its
// server can't. The pages come from a small server of this file's own, which
// the tests stop, hang and upgrade; it serves the same build.

const BUILD = new URL("../../backend/feedora/static/", import.meta.url)
	.pathname;
const TYPES: Record<string, string> = {
	".html": "text/html",
	".js": "text/javascript",
	".css": "text/css",
	".svg": "image/svg+xml",
	".woff2": "font/woff2",
};

type State = "up" | "gone" | "hangs" | "restarts" | "signs in";

class Site {
	state: State = "up";
	/** What an upgrade replaces in the files' names and in sw.js. */
	renamed: [from: string, to: string][] = [];
	asked: string[] = [];
	private server: Server;

	constructor() {
		this.server = createServer((request, response) => {
			const { pathname } = new URL(request.url ?? "/", "http://site");
			this.asked.push(pathname);
			if (this.state === "gone") return void request.socket.destroy();
			if (this.state === "hangs") return;
			if (this.state === "restarts")
				return void response.writeHead(503).end("Bad gateway");
			if (this.state === "signs in")
				return void response
					.writeHead(200, { "Content-Type": "text/html" })
					.end("<h1>Proxy sign-in</h1>");
			let name = pathname.slice(1);
			for (const [from, to] of this.renamed) name = name.replace(to, from);
			const path = join(BUILD, name);
			const found = name && existsSync(path) ? path : join(BUILD, "index.html");
			let body: Buffer | string = readFileSync(found);
			if (name === "sw.js")
				for (const [from, to] of this.renamed)
					body = body.toString().replace(from, to);
			response
				.writeHead(200, {
					"Content-Type": TYPES[extname(found)] ?? "text/plain",
					"Cache-Control": name.startsWith("assets/")
						? "public, max-age=31536000, immutable"
						: "no-cache",
				})
				.end(body);
		});
	}

	async start(): Promise<string> {
		await new Promise<void>((done) => this.server.listen(0, "127.0.0.1", done));
		const { port } = this.server.address() as AddressInfo;
		return `http://127.0.0.1:${port}`;
	}

	stop() {
		this.server.closeAllConnections();
		this.server.close();
	}
}

let site: Site;
let origin: string;
test.beforeEach(async () => {
	site = new Site();
	origin = await site.start();
});
test.afterEach(() => site.stop());

/** Opens the app and waits until the service worker answers for it. */
async function install(page: Page) {
	await serveStatus(page);
	await page.goto(origin);
	await page.evaluate(async () => {
		const controlled = new Promise((resolve) =>
			navigator.serviceWorker.addEventListener("controllerchange", resolve),
		);
		await navigator.serviceWorker.register("/sw.js");
		await controlled;
	});
}

const keptCaches = (page: Page) => page.evaluate(() => caches.keys());
const opened = (page: Page) =>
	expect(page.getByRole("heading", { name: "Stream" })).toBeVisible();

for (const state of ["gone", "hangs", "restarts"] as const) {
	test(`the app opens while its server is ${state}`, async ({ page }) => {
		await install(page);
		site.state = state;
		await page.goto(`${origin}/starred`);
		await expect(page.getByRole("heading", { name: "Starred" })).toBeVisible();
		// A page not opened yet: its code is kept too.
		await page.goto(`${origin}/settings`);
		await expect(
			page.getByRole("heading", { name: "Settings", exact: true }),
		).toBeVisible();
	});
}

test("the server's page comes first, and the API is never answered for", async ({
	page,
}) => {
	await install(page);
	site.asked = [];
	await page.goto(`${origin}/`);
	await opened(page);
	expect(site.asked).toContain("/");

	site.state = "gone";
	const answer = await page.evaluate(() =>
		fetch("/api/nothing").then(
			() => "answered",
			() => "lost",
		),
	);
	expect(answer).toBe("lost");
	for (const path of ["api/system/database", "feeds/token", "licenses.txt"])
		await expect(page.goto(`${origin}/${path}`)).rejects.toThrow();
});

test("another page than this version's keeps the worker from installing", async ({
	page,
}) => {
	await serveStatus(page);
	await page.goto(origin);
	await opened(page);
	// Read by the browser before the proxy's session ends.
	const worker = readFileSync(join(BUILD, "sw.js"), "utf8");
	await page
		.context()
		.route("**/sw.js", (route) =>
			route.fulfill({ contentType: "text/javascript", body: worker }),
		);
	site.state = "signs in";
	const state = await page.evaluate(async () => {
		const registration = await navigator.serviceWorker.register("/sw.js");
		const installing = registration.installing;
		return new Promise((resolve) =>
			installing?.addEventListener("statechange", () =>
				resolve(installing.state),
			),
		);
	});
	expect(state).toBe("redundant");
	expect(await keptCaches(page)).toEqual([]);
});

test("a proxy's page isn't kept in a file's place", async ({ page }) => {
	await install(page);
	const worker = readFileSync(join(BUILD, "sw.js"), "utf8");
	const french = /\/assets\/fr-[\w-]{8}\.js/.exec(worker)?.[0] ?? "";
	const typeOf = () =>
		page.evaluate(
			(url) =>
				// Past the browser's own cache.
				fetch(url, { cache: "reload" }).then((response) =>
					response.headers.get("Content-Type"),
				),
			french,
		);
	site.state = "signs in";
	expect(await typeOf()).toBe("text/html");
	site.state = "up";
	expect(await typeOf()).toBe("text/javascript");
});

test("an upgrade keeps the language used, and the version before for its open pages", async ({
	page,
}) => {
	await install(page);
	const worker = readFileSync(join(BUILD, "sw.js"), "utf8");
	const french = /\/assets\/fr-[\w-]{8}\.js/.exec(worker)?.[0] ?? "";
	const id = /id":"(\w+)"/.exec(worker)?.[1] ?? "";
	await page.evaluate((url) => fetch(url), french);

	/** The server is upgraded, and the browser checks for a new worker. */
	const upgrade = async (to: string) => {
		const name = french.slice(1);
		site.renamed = [
			[name, name.replace(/.{8}\.js$/, `${to.repeat(8)}.js`)],
			[id, `${id}${to}`],
		];
		await page.evaluate(async () => {
			const controlled = new Promise((resolve) =>
				navigator.serviceWorker.addEventListener("controllerchange", resolve),
			);
			const registration = await navigator.serviceWorker.ready;
			await registration.update();
			await controlled;
		});
	};
	await upgrade("2");
	const names = [id, `${id}2`].map((name) => `feedora-app-${name}`);
	expect((await keptCaches(page)).sort()).toEqual(names);
	await upgrade("3");
	await expect
		.poll(async () => (await keptCaches(page)).sort())
		.toEqual([`feedora-app-${id}2`, `feedora-app-${id}3`]);

	// The new name of a file used under the old one.
	site.state = "gone";
	const kept = await page.evaluate(
		(url) => fetch(url).then((response) => response.ok),
		french.replace(/.{8}\.js$/, "33333333.js"),
	);
	expect(kept).toBe(true);
	await page.reload();
	await opened(page);
});
