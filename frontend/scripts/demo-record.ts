// SPDX-License-Identifier: AGPL-3.0-only

/// <reference types="node" />
// Records the demo's answers from a real Feedora (architecture §4, Demo):
// signs in, walks every screen and article, keeps every `/api` answer, each
// list in full, and the pictures, audio and media the pages load, then
// checks the demo build against them, pressing what a visitor can.
//
//   npm run build:demo
//   node scripts/demo-record.ts <server URL> <dist-demo> [sites]
//
// [sites]: a folder with one folder per invented site, named after its host
// (the demo-sites asset), served in their place.
//
// FEEDORA_DEMO_USER and FEEDORA_DEMO_PASSWORD sign in. It writes
// <dist-demo>/demo/answers.json and the files beside it, and fails when a
// screen of the demo, or a control on it, asks for an answer it couldn't
// record or for a change the demo refuses.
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

type Row = { id: number; title: string; story_others: number };
/** A list's articles in order, with the rows that stand for a story. */
type List = {
	ids: number[];
	newest: string | null;
	others: Record<string, number>;
};
type Digest = {
	id?: number;
	episodes?: { number: number; file: boolean }[];
};

/** A list as recorded; its rows join `rows`, each with the story it has in the
    lists that group stories: the others show it alone. */
export function listOf(
	items: Row[],
	newest: string | null,
	rows: Record<string, Row>,
): List {
	const others: Record<string, number> = {};
	for (const row of items) {
		if (row.story_others > 0) others[row.id] = row.story_others;
		const known = rows[row.id]?.story_others ?? 0;
		rows[row.id] = {
			...row,
			story_others: Math.max(known, row.story_others),
		};
	}
	return { ids: items.map(({ id }) => id), newest, others };
}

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
	const lists: Record<string, List> = {};
	for (const [view, id] of views) {
		for (const order of ORDERS) {
			const all: Row[] = [];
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
				all.push(...page_.items);
				cursor = page_.next_cursor;
			} while (cursor);
			lists[`${view}:${id ?? ""}:${order}`] = listOf(all, newest, rows);
		}
	}
	// An article read with its story from the start is in no list: Also covered
	// by still opens it, and search finds it.
	for (const listed of Object.keys(rows)) {
		const { story } = await get<{ story: Row[] }>(`/api/items/${listed}`);
		for (const { id, title } of story) {
			if (rows[id]) continue;
			const found = await get<{ items: (Row & { snippet: unknown })[] }>(
				`/api/search?q=${encodeURIComponent(title)}`,
			);
			const row = found.items.find((item) => item.id === id);
			if (!row) throw new Error(`Article ${id} isn't found by its title`);
			const { snippet: _, ...kept } = row;
			rows[id] = kept;
		}
	}
	for (const id of Object.keys(rows)) {
		screens.push(`/item/${id}`);
		const { items } = await get<{ items: Row[] }>(`/api/items/${id}/similar`);
		lists[`similar:${id}:`] = listOf(items, null, rows);
	}

	for (const path of screens) await open(path);
	// Asked by dialogs no screen opens: Supported sites, and each article's chat
	// and Why this article?
	// Read in full: the browser never ends an answer left unread.
	await page.evaluate(
		async (paths) => {
			for (const path of paths) await (await fetch(path)).text();
		},
		[
			"/api/sources/supported",
			...Object.keys(rows).flatMap((id) => [
				`/api/items/${id}/chat`,
				`/api/items/${id}/why`,
			]),
		],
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

// What a visitor can press: a control that isn't greyed out.
const PRESSED =
	"main :is(button, [role=switch]):not(:disabled, [aria-disabled=true]):visible";
const MENU_ITEM = "[role^=menuitem]:not([aria-disabled=true]):visible";

/** Presses, with the keyboard, each control of a screen that isn't greyed out,
    and each item of the menus they open. Each time in a new page, which kept
    nothing of what was pressed before. */
async function pressAll(newPage: () => Promise<Page>, path: string) {
	const press = async (index: number, item?: number) => {
		const page = await newPage();
		await settle(page, path);
		await page.locator(PRESSED).nth(index).press("Space");
		if (item !== undefined)
			await page.locator(MENU_ITEM).nth(item).press("Enter");
		// The load ended before the press: what it loads, such as the chat's
		// code and then its answer, has only this long.
		await page.waitForTimeout(1000);
		const items = await page.locator(MENU_ITEM).count();
		await page.close();
		return items;
	};
	const page = await newPage();
	await settle(page, path);
	const controls = await page.locator(PRESSED).count();
	await page.close();
	for (let index = 0; index < controls; index++) {
		const items = await press(index);
		for (let item = 0; item < items; item++) await press(index, item);
	}
}

/** What the demo's screens, and what can be pressed on `pressed`, asked for
    in vain: an answer not recorded, or a change it refuses. */
async function check(
	out: string,
	screens: string[],
	pressed: string[],
): Promise<string[]> {
	const host = await serve(out);
	const browser = await chromium.launch();
	const failed = new Set<string>();
	const newPage = async () => {
		const page = await browser.newPage({ baseURL: host.url });
		page.on("console", (message) => {
			const [, what] =
				/^demo: ((?:not recorded|refused): .*)$/.exec(message.text()) ?? [];
			if (what) failed.add(`${new URL(page.url()).pathname}: ${what}`);
		});
		return page;
	};
	const page = await newPage();
	for (const path of screens) {
		await settle(page, path);
		const linked = await page
			.locator('a[href^="/item/"]')
			.evaluateAll((links) => links.map((link) => link.getAttribute("href")));
		for (const href of linked)
			if (href && !screens.includes(href))
				failed.add(`${path}: links to ${href}`);
	}
	// A few at a time: each control opens its screen in a page of its own.
	const waiting = [...pressed];
	await Promise.all(
		Array.from({ length: 4 }, async () => {
			for (let path = waiting.shift(); path; path = waiting.shift())
				await pressAll(newPage, path);
		}),
	);
	await browser.close();
	host.close();
	return [...failed].sort();
}

const [server, out, sites] = process.argv.slice(2);
// Run, not imported by its test.
if (process.argv[1] === fileURLToPath(import.meta.url)) {
	if (!server || !out)
		throw new Error(
			"usage: node scripts/demo-record.ts <server URL> <dist-demo> [sites]",
		);
	const screens = await record(server, out, sites);
	// Not Pick articles, which nothing in the demo opens.
	const pressed = screens.filter((path) => path !== "/digests/pick");
	const one = (start: string) =>
		pressed.filter((path) => path.startsWith(start)).slice(0, 1);
	const failed = await check(out, screens, [
		...pressed.filter((path) => PAGES.includes(path)),
		...["/item/", "/digests/", "/source/", "/sources/"].flatMap(one),
	]);
	if (failed.length) {
		console.error(`Not available in the demo:\n${failed.join("\n")}`);
		process.exit(1);
	}
}
