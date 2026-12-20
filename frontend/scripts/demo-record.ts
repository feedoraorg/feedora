/// <reference types="node" />
// Records the demo's answers from a real Feedora (architecture §4, Demo):
// signs in, walks every screen and article, keeps every `/api` answer, each
// list in full, and the pictures, audio and media the pages load, then
// checks the demo build against them.
//
//   npm run build:demo
//   node scripts/demo-record.ts <server URL> <dist-demo>
//
// FEEDORA_DEMO_USER and FEEDORA_DEMO_PASSWORD sign in. It writes
// <dist-demo>/demo/answers.json and the files beside it, and fails when a
// screen of the demo asks for an answer it couldn't record.
import { mkdirSync, writeFileSync } from "node:fs";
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

/** Where a file the pages load from another site is kept in the demo. */
export function localPath(url: URL): string {
	return `/demo/files/${url.hostname}${url.pathname}`;
}

/** `answers` with every address in `moved` replaced by its local path. */
export function rewrite(answers: string, moved: Map<string, string>): string {
	let text = answers;
	// The longest first, so that no address is cut inside a longer one.
	for (const url of [...moved.keys()].sort((a, b) => b.length - a.length)) {
		text = text.split(JSON.stringify(url).slice(1, -1)).join(moved.get(url));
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
const PAGES = [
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
	"/settings",
];

type Row = { id: number };

async function settle(page: Page, path: string) {
	await page.goto(path);
	await page.waitForLoadState("networkidle");
}

async function record(server: string, out: string) {
	const browser = await chromium.launch();
	const context = await browser.newContext({
		ignoreHTTPSErrors: true,
		baseURL: server,
	});
	const page = await context.newPage();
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
				else if (response.ok()) save(url.pathname, await response.body());
			} else if (
				url.origin !== new URL(server).origin &&
				(kind === "image" || kind === "media") &&
				response.ok()
			) {
				moved.set(url.href, localPath(url));
				save(localPath(url), await response.body());
			}
		} catch {
			// A response the page let go of before it ended: not needed.
		}
	};
	// Each answer is read in full before the next screen opens.
	const reading = new Set<Promise<void>>();
	page.on("response", (response) => {
		const read = keep(response);
		reading.add(read);
		void read.finally(() => reading.delete(read));
	});
	const settle = async (path: string) => {
		await page.goto(path);
		await page.waitForLoadState("networkidle");
		await Promise.all(reading);
	};

	await settle("/login");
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

	for (const path of screens) await settle(path);
	// Media the articles link to, such as podcast episodes.
	for (const [key, answer] of Object.entries(answers)) {
		const media =
			/^GET \/api\/items\/\d+$/.test(key) && "json" in answer
				? (answer.json as { media?: { url: string } | null }).media
				: null;
		if (!media) continue;
		const url = new URL(media.url);
		const response = await page.request.get(url.href);
		if (response.ok()) {
			moved.set(url.href, localPath(url));
			save(localPath(url), await response.body());
		}
	}
	await browser.close();
	const text = rewrite(JSON.stringify({ answers, rows, lists }), moved);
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

const [server, out] = process.argv.slice(2);
// Run, not imported by its test.
if (process.argv[1] === fileURLToPath(import.meta.url)) {
	if (!server || !out)
		throw new Error(
			"usage: node scripts/demo-record.ts <server URL> <dist-demo>",
		);
	const screens = await record(server, out);
	const missing = await check(out, screens);
	if (missing.length) {
		console.error(`Not recorded:\n${missing.join("\n")}`);
		process.exit(1);
	}
}
