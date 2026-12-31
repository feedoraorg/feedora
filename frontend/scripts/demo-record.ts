// SPDX-License-Identifier: AGPL-3.0-only

/// <reference types="node" />
// Records the demo's answers from a real Feedora (architecture §4, Demo):
// signs in, walks every screen and article, keeps every `/api` answer, each
// list in full, and the pictures, audio and media the pages load, then
// checks the demo build against them.
//
//   npm run build:demo
//   node scripts/demo-record.ts <server URL> <dist-demo> [sites]
//
// [sites]: a folder with one folder per invented site, named after its host
// (the demo-sites asset), served in their place.
//
// FEEDORA_DEMO_USER and FEEDORA_DEMO_PASSWORD sign in. It writes
// <dist-demo>/demo/answers.json and the files beside it, and fails when a
// screen of the demo asks for an answer it couldn't record.
import {
	existsSync,
	mkdirSync,
	readFileSync,
	statSync,
	writeFileSync,
} from "node:fs";
import { readFile, stat } from "node:fs/promises";
import { createServer } from "node:http";
import { dirname, extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium, type Page, type Response } from "@playwright/test";

type Recorded =
	| { status: number; json: unknown }
	| { status: number; events: { event: string; data: unknown }[] };

/** As the demo finds an answer (src/demo/answers.ts `answerKey`). */
export function answerKey(method: string, url: URL): string {
	const params = [...url.searchParams].sort(([a], [b]) =>
		a < b ? -1 : a > b ? 1 : 0,
	);
	const query = new URLSearchParams(params).toString();
	return `${method.toUpperCase()} ${url.pathname}${query ? `?${query}` : ""}`;
}

/** A server-sent events body as the demo replays it. */
export function parseEvents(text: string): { event: string; data: unknown }[] {
	return text
		.replace(/\r\n?/g, "\n")
		.split("\n\n")
		.flatMap((block) => {
			const event = /^event:\s*(.*)$/m.exec(block)?.[1]?.trim() ?? "message";
			const data = /^data:\s*(.*)$/m.exec(block)?.[1];
			if (!data) return [];
			try {
				return [{ event, data: JSON.parse(data) as unknown }];
			} catch {
				return [];
			}
		});
}

/** Stands for the demo's own address in the answers, which the demo puts
    back as it loads them (src/demo/answers.ts `HOST`): a path alone would be
    read against the article's address, as the reader reads its links. */
export const HOST = "https://feedora-demo.invalid";

/** Where a file from another site is kept in the demo. */
export function localPath(url: URL): string {
	return `/demo/files/${url.hostname}${url.pathname}`;
}

const EXTENSIONS: Record<string, string> = {
	"image/jpeg": ".jpg",
	"image/png": ".png",
	"image/webp": ".webp",
	"image/gif": ".gif",
	"image/svg+xml": ".svg",
	"image/x-icon": ".ico",
	"image/vnd.microsoft.icon": ".ico",
};

/** Where a picture Feedora serves, such as an article's, is kept: with an
    extension, so that a static host gives its type. */
export function picturePath(url: URL, type: string): string {
	const extension = EXTENSIONS[type.split(";")[0]?.trim() ?? ""] ?? "";
	return `/demo/files${url.pathname}${extension}`;
}

/** The addresses of media files on other sites that `text` names: pictures,
    audio and video, which a screen may never load (a video waits for Play).
    A video link's `#feedora-media&…` stays out of its address, and the poster
    it names is one more address. */
export function mediaAddresses(text: string, own: string): string[] {
	const found: string[] = [];
	for (const [, address, fragment] of text.matchAll(
		/(https?:\/\/[^\s"'()<>\\#]+?\.(?:jpe?g|png|webp|gif|svg|avif|mp3|m4a|ogg|opus|wav|mp4|webm|mov)(?:\?[^\s"'()<>\\#]*)?)(#[^\s"'()<>\\]*)?(?=[\s"'()<>\\]|$)/gi,
	)) {
		if (address) found.push(address);
		const poster = fragment?.startsWith("#feedora-media")
			? new URLSearchParams(fragment.slice(1)).get("poster")
			: null;
		if (poster && /^https?:\/\//.test(poster)) found.push(poster);
	}
	return [...new Set(found)].filter((url) => new URL(url).origin !== own);
}

/** The pictures Feedora itself serves that `text` names: articles' pictures
    and sources' icons. A screen loads only those it shows, so not a read
    article's under Unread, nor one far down a list. */
export function ownPictures(text: string): string[] {
	return [
		...new Set(
			text.match(/\/api\/(?:items\/\d+\/picture|sources\/\d+\/icon)\?v=\d+/g),
		),
	];
}

/** `answers` with every address in `moved` replaced by its local path, also
    where a video link's fragment names it encoded, as its poster. */
export function rewrite(answers: string, moved: Map<string, string>): string {
	let text = answers;
	// The longest first, so that no address is cut inside a longer one.
	for (const url of [...moved.keys()].sort((a, b) => b.length - a.length)) {
		const local = moved.get(url) ?? url;
		text = text.split(JSON.stringify(url).slice(1, -1)).join(local);
		text = text.split(encodeURIComponent(url)).join(encodeURIComponent(local));
	}
	return text;
}

const VIEWS = ["stream", "today", "starred", "picked"] as const;
const ORDERS = ["newest", "oldest", "top"] as const;
// Each kind of list, where its ids are listed, and its app path.
const LISTS = [
	["source", "/api/sources", "/source"],
	["saved", "/api/saved-searches", "/saved"],
	["topic", "/api/topics", "/topic"],
	["category", "/api/categories", "/category"],
	["trend", "/api/trends", "/trending"],
] as const;
/** The screens that aren't a list, an article, a digest or a source. */
export const PAGES = [
	"/",
	"/today",
	"/starred",
	"/picked",
	"/trending",
	"/digests",
	"/digests/pick",
	"/highlights",
	"/sources",
	"/system",
	// Each section of Settings (features/settings/sections.ts), which asks for
	// its answers once it opens.
	"/settings#sources",
	"/settings#ai",
	"/settings#audio",
	"/settings#appearance",
	"/settings#account",
	"/settings#data",
];

type Row = { id: number };
type Digest = {
	id?: number;
	episodes?: { number: number; file: boolean }[];
};

/** Opens a screen and waits for what it loads. From a blank page: another
    hash of the open page's address loads nothing, and the wait would end
    before the section asked for its answers. */
async function settle(page: Page, path: string) {
	if (path.includes("#")) await page.goto("about:blank");
	await page.goto(path);
	await page.waitForLoadState("networkidle");
}

async function record(server: string, out: string, sites?: string) {
	const browser = await chromium.launch();
	const context = await browser.newContext({
		ignoreHTTPSErrors: true,
		baseURL: server,
	});
	const page = await context.newPage();
	// The invented sites, from their folder when one is given (the
	// demo-sites asset): a runner can't reach them by name.
	const siteFile = (url: URL) => {
		if (!sites || !existsSync(join(sites, url.hostname))) return null;
		const file = join(
			sites,
			url.hostname,
			normalize(decodeURIComponent(url.pathname)),
		);
		return existsSync(file) && statSync(file).isDirectory()
			? join(file, "index.html")
			: file;
	};
	await context.route(
		(url) => url.origin !== new URL(server).origin,
		(route) => {
			const file = siteFile(new URL(route.request().url()));
			if (!file) return route.continue();
			return existsSync(file)
				? route.fulfill({ path: file })
				: route.fulfill({ status: 404 });
		},
	);
	const fetchFile = async (url: URL): Promise<Buffer | null> => {
		const file = siteFile(url);
		if (file) return existsSync(file) ? readFileSync(file) : null;
		const response = await page.request.get(url.href);
		return response.ok() ? await response.body() : null;
	};
	const answers: Record<string, Recorded> = {};
	const moved = new Map<string, string>();
	const save = (path: string, body: Buffer) => {
		const file = join(out, normalize(path));
		mkdirSync(dirname(file), { recursive: true });
		writeFileSync(file, body);
	};
	// The recording mustn't change the database: an article it opens stays
	// unread. Changes get the demo's own answer.
	await page.route("**/api/**", (route) =>
		route.request().method() === "GET" ||
		new URL(route.request().url()).pathname === "/api/auth/login"
			? route.continue()
			: route.fulfill({
					status: 403,
					contentType: "application/problem+json",
					body: JSON.stringify({
						code: "demo_read_only",
						detail: "demo_read_only",
					}),
				}),
	);
	const keep = async (response: Response) => {
		const url = new URL(response.url());
		const type = response.headers()["content-type"] ?? "";
		const kind = response.request().resourceType();
		try {
			if (
				url.origin === new URL(server).origin &&
				url.pathname.startsWith("/api/")
			) {
				const key = answerKey(response.request().method(), url);
				const status = response.status();
				if (status === 204) answers[key] = { status, json: null };
				else if (/^application\/(problem\+)?json/.test(type))
					answers[key] = { status, json: await response.json() };
				else if (type.startsWith("text/event-stream"))
					answers[key] = { status, events: parseEvents(await response.text()) };
				else if (response.ok() && type.startsWith("image/")) {
					const path = picturePath(url, type);
					moved.set(url.pathname + url.search, HOST + path);
					save(path, await response.body());
				} else if (response.ok()) save(url.pathname, await response.body());
			} else if (
				url.origin !== new URL(server).origin &&
				(kind === "image" || kind === "media") &&
				response.ok()
			) {
				moved.set(url.href, HOST + localPath(url));
				save(localPath(url), await response.body());
			}
		} catch {
			// A response the page let go of before it ended: not needed.
		}
	};
	// Each answer is read in full before the next screen opens.
	const reading = new Set<Promise<void>>();
	const recorded_at = new Date().toISOString();
	page.on("response", (response) => {
		const read = keep(response);
		reading.add(read);
		void read.finally(() => reading.delete(read));
	});
	const open = async (path: string) => {
		await settle(page, path);
		await Promise.all(reading);
	};

	await open("/login");
	await page.getByLabel("Username").fill(process.env.FEEDORA_DEMO_USER ?? "");
	await page
		.getByLabel("Password", { exact: true })
		.fill(process.env.FEEDORA_DEMO_PASSWORD ?? "");
	await page.getByRole("button", { name: "Sign in" }).click();
	await page.waitForURL((url) => url.pathname === "/");
	delete answers["POST /api/auth/login"];

	const get = async <T>(path: string): Promise<T> => {
		const response = await page.request.get(path);
		if (!response.ok()) throw new Error(`${path}: HTTP ${response.status()}`);
		return (await response.json()) as T;
	};
	const screens = [...PAGES];
	const views: [string, number | null][] = VIEWS.map((view) => [view, null]);
	for (const [view, route, path] of LISTS) {
		const listed = await get<{ id: number }[] | { trends: { id: number }[] }>(
			route,
		);
		for (const { id } of Array.isArray(listed) ? listed : listed.trends) {
			views.push([view, id]);
			screens.push(`${path}/${id}`);
		}
	}
	for (const { id } of await get<{ id: number }[]>("/api/digests"))
		screens.push(`/digests/${id}`);
	for (const { id } of await get<{ id: number }[]>("/api/sources"))
		screens.push(`/sources/${id}`);

	// Every list in full, with nothing left out as read.
	const rows: Record<string, Row> = {};
	const lists: Record<string, { ids: number[]; newest: string | null }> = {};
	for (const [view, id] of views) {
		for (const order of ORDERS) {
			const ids: number[] = [];
			let cursor: string | null = null;
			let newest: string | null = null;
			do {
				const query = new URLSearchParams({ view, order, unread: "false" });
				if (id !== null) query.set("id", String(id));
				if (cursor) query.set("cursor", cursor);
				const page_ = await get<{
					items: Row[];
					next_cursor: string | null;
					newest: string | null;
				}>(`/api/items?${query}`);
				newest ??= page_.newest;
				for (const row of page_.items) {
					rows[row.id] = row;
					ids.push(row.id);
				}
				cursor = page_.next_cursor;
			} while (cursor);
			lists[`${view}:${id ?? ""}:${order}`] = { ids, newest };
		}
	}
	for (const id of Object.keys(rows)) screens.push(`/item/${id}`);

	for (const path of screens) await open(path);
	// Asked by a dialog no screen opens: Supported sites.
	// Read in full: the browser never ends an answer left unread.
	await page.evaluate(() =>
		fetch("/api/sources/supported").then((response) => response.text()),
	);
	await page.waitForLoadState("networkidle");
	await Promise.all(reading);
	// The digests' audio, which the player asks for by its address.
	for (const answer of Object.values(answers)) {
		const digest = "json" in answer ? (answer.json as Digest | null) : null;
		for (const episode of digest?.episodes ?? []) {
			if (!episode.file) continue;
			const path = `/api/digests/${digest?.id}/episodes/${episode.number}/audio`;
			const response = await page.request.get(path);
			if (response.ok()) save(path, await response.body());
		}
	}
	// Media the answers name that no screen loaded, such as podcast episodes.
	const own = new URL(server).origin;
	for (const address of mediaAddresses(JSON.stringify(answers), own)) {
		if (moved.has(address)) continue;
		const url = new URL(address);
		const body = await fetchFile(url);
		if (!body) continue;
		moved.set(address, HOST + localPath(url));
		save(localPath(url), body);
	}
	// The account the demo's own sign-in takes (demo-functions/gate.ts).
	answers["GET /api/account"] = { status: 200, json: { username: "demo" } };
	const recorded = JSON.stringify({ recorded_at, answers, rows, lists });
	for (const address of ownPictures(recorded)) {
		if (moved.has(address)) continue;
		const response = await page.request.get(address);
		if (!response.ok())
			throw new Error(`${address}: HTTP ${response.status()}`);
		const url = new URL(address, server);
		const path = picturePath(url, response.headers()["content-type"] ?? "");
		moved.set(address, HOST + path);
		save(path, await response.body());
	}
	await browser.close();
	// Feedora's own address too, in the feeds of its lists.
	const text = rewrite(recorded, new Map([...moved, [own, HOST]]));
	save("/demo/answers.json", Buffer.from(text));
	console.log(
		`${Object.keys(answers).length} answers, ${Object.keys(rows).length} articles, ${moved.size} files`,
	);
	return screens;
}

/** Serves `root` as the demo's host does: a file, else the app's page. */
function serve(root: string): Promise<{ url: string; close: () => void }> {
	const types: Record<string, string> = {
		".html": "text/html",
		".js": "text/javascript",
		".css": "text/css",
		".json": "application/json",
		".svg": "image/svg+xml",
		".woff2": "font/woff2",
	};
	const server = createServer(async (request, response) => {
		let file = join(
			root,
			normalize(
				decodeURIComponent(new URL(request.url ?? "/", "http://x").pathname),
			),
		);
		if (!(await stat(file).catch(() => null))?.isFile())
			file = join(root, "index.html");
		response.writeHead(200, {
			"Content-Type": types[extname(file)] ?? "application/octet-stream",
		});
		response.end(await readFile(file));
	});
	return new Promise((resolve) =>
		server.listen(0, "127.0.0.1", () => {
			const address = server.address();
			const port = typeof address === "object" && address ? address.port : 0;
			resolve({ url: `http://127.0.0.1:${port}`, close: () => server.close() });
		}),
	);
}

/** The answers the demo's screens asked for and didn't find. */
async function check(out: string, screens: string[]): Promise<string[]> {
	const host = await serve(out);
	const browser = await chromium.launch();
	const page = await browser.newPage({ baseURL: host.url });
	const missing = new Set<string>();
	page.on("console", (message) => {
		const [, key] = /^demo: not recorded: (.*)$/.exec(message.text()) ?? [];
		if (key) missing.add(key);
	});
	for (const path of screens) await settle(page, path);
	await browser.close();
	host.close();
	return [...missing].sort();
}

const [server, out, sites] = process.argv.slice(2);
// Run, not imported by its test.
if (process.argv[1] === fileURLToPath(import.meta.url)) {
	if (!server || !out)
		throw new Error(
			"usage: node scripts/demo-record.ts <server URL> <dist-demo> [sites]",
		);
	const screens = await record(server, out, sites);
	const missing = await check(out, screens);
	if (missing.length) {
		console.error(`Not recorded:\n${missing.join("\n")}`);
		process.exit(1);
	}
}
