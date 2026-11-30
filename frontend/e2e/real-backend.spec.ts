import { type ChildProcess, spawn } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { createServer, type Server } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, test } from "@playwright/test";

// The one flow that runs on the real backend from the first run to the Reader
// (architecture §18): every other test stubs the API. It starts a Feedora of
// its own, on a fresh data folder, so that it can read its setup code and
// fetch from this machine (FEEDORA_TEST_LOOPBACK, §7.3), and a site serving a
// feed and its article on a loopback port. The server the other tests share
// has neither, and this one's account never reaches it.

const TITLE = "Lighthouse keepers return to the island";
const SENTENCE =
	"The keepers walked the last mile along the causeway at low tide.";

function articlePage(): string {
	const paragraphs = [
		SENTENCE,
		"For forty years the lamp had run itself, watched from the mainland by a camera and a radio link that failed every winter.",
		"Now the trust that owns the tower has found the money for two keepers again, who will live in the cottages beside it from spring to autumn.",
		"They will paint the gallery, mend the shutters and open the stair to visitors on the days the sea allows a crossing.",
		"The village below has waited a long time for lights in those windows, and the school has already asked for the first visit.",
	];
	return `<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>${TITLE}</title></head><body><main><article><h1>${TITLE}</h1>
${paragraphs.map((p) => `<p>${p}</p>`).join("\n")}
</article></main></body></html>`;
}

function feed(origin: string): string {
	return `<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0"><channel><title>Island News</title><link>${origin}/</link>
<description>News from the island</description>
<item><title>${TITLE}</title><link>${origin}/keepers</link>
<guid>${origin}/keepers</guid><pubDate>${new Date().toUTCString()}</pubDate>
<description>Two keepers again, after forty years.</description></item>
</channel></rss>`;
}

async function listen(server: Server, port = 0): Promise<number> {
	await new Promise<void>((resolve) =>
		server.listen(port, "127.0.0.1", resolve),
	);
	const address = server.address();
	if (address === null || typeof address === "string")
		throw new Error("No port");
	return address.port;
}

async function freePort(): Promise<number> {
	const server = createServer();
	const port = await listen(server);
	await new Promise((resolve) => server.close(resolve));
	return port;
}

const DEAD_PROXY = "http://127.0.0.1:9";
const NO_INTERNET = Object.fromEntries(
	["HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"]
		.flatMap((name) => [name, name.toLowerCase()])
		.map((name) => [name, DEAD_PROXY])
		.concat([
			["NO_PROXY", "127.0.0.1"],
			["no_proxy", "127.0.0.1"],
		]),
);

// What uv needs from this shell, and nothing else of it: no FEEDORA_*
// setting or key of the developer's reaches this server.
const TOOLS = Object.fromEntries(
	Object.entries(process.env).filter(
		([name]) =>
			["PATH", "HOME", "TMPDIR"].includes(name) || name.startsWith("UV_"),
	),
);

/** Starts Feedora; resolves with its setup code, read from its log. */
function startFeedora(
	port: number,
	dataDir: string,
): { process: ChildProcess; code: Promise<string>; log: () => string } {
	const child = spawn("uv", ["run", "feedora", "serve"], {
		cwd: new URL("../../backend", import.meta.url),
		env: {
			...TOOLS,
			FEEDORA_DATA_DIR: dataDir,
			FEEDORA_PUBLIC_URL: `http://127.0.0.1:${port}`,
			FEEDORA_HOST: "127.0.0.1",
			FEEDORA_PORT: String(port),
			FEEDORA_TEST_LOOPBACK: "1",
			// Nothing beyond this machine: the embedding model's download (and
			// any other request out) goes to a proxy that isn't there, and
			// fails at once.
			...NO_INTERNET,
		},
		stdio: ["ignore", "pipe", "pipe"],
	});
	let log = "";
	const code = new Promise<string>((resolve, reject) => {
		const read = (data: Buffer) => {
			log += data.toString();
			const found = /setup code .*code=([A-Z0-9-]+)/.exec(log);
			if (found?.[1]) resolve(found[1]);
		};
		child.stdout?.on("data", read);
		child.stderr?.on("data", read);
		child.once("exit", (status) =>
			reject(
				new Error(`Feedora exited (${status}) before its setup code:\n${log}`),
			),
		);
	});
	return { process: child, code, log: () => log };
}

async function stop(child: ChildProcess): Promise<void> {
	if (child.exitCode !== null) return;
	const exited = new Promise((resolve) => child.once("exit", resolve));
	child.kill("SIGTERM");
	await exited;
}

let site: Server;
let siteOrigin: string;
let feedora: ChildProcess;
let feedoraLog: () => string = () => "";
let feedoraUrl: string;
let setupCode: string;
let dataDir: string;

test.beforeAll(async () => {
	site = createServer((request, response) => {
		if (request.url === "/feed.xml") {
			response.writeHead(200, { "content-type": "application/rss+xml" });
			response.end(feed(siteOrigin));
		} else if (request.url === "/keepers") {
			response.writeHead(200, { "content-type": "text/html; charset=utf-8" });
			response.end(articlePage());
		} else {
			response.writeHead(404).end();
		}
	});
	siteOrigin = `http://127.0.0.1:${await listen(site)}`;

	dataDir = mkdtempSync(join(tmpdir(), "feedora-e2e-real-"));
	const port = await freePort();
	feedoraUrl = `http://127.0.0.1:${port}`;
	const started = startFeedora(port, dataDir);
	feedora = started.process;
	feedoraLog = started.log;
	setupCode = await started.code;
	await expect
		.poll(
			async () =>
				(await fetch(`${feedoraUrl}/healthz`).catch(() => null))?.status,
			{
				timeout: 30_000,
			},
		)
		.toBe(200);
});

// Its log, with a failure: what the backend did is the first thing to read.
// It lands in the test's output folder, kept as the job's artifact on CI.
test.afterEach(() => {
	const info = test.info();
	if (info.status !== info.expectedStatus)
		writeFileSync(info.outputPath("feedora.log"), feedoraLog());
});

test.afterAll(async () => {
	if (feedora) await stop(feedora);
	await new Promise((resolve) => site?.close(resolve));
	if (dataDir) rmSync(dataDir, { recursive: true, force: true });
});

test("set up, add a feed, read its article, and it stays read", async ({
	page,
}) => {
	test.setTimeout(90_000);
	await page.goto(`${feedoraUrl}/`);
	await expect(
		page.getByRole("heading", { name: "Set up Feedora" }),
	).toBeVisible();
	await page.getByLabel("Setup code").fill(setupCode);
	await page.getByLabel("Username").fill("Reader");
	await page.getByLabel("Password").fill("Feedora1");
	await page.getByRole("button", { name: "Create the account" }).click();

	await expect(
		page.getByRole("heading", { name: "Add your first sources" }),
	).toBeVisible();
	await page
		.getByRole("textbox", { name: "Address" })
		.fill(`${siteOrigin}/feed.xml`);
	await page.getByRole("button", { name: "Preview" }).click();
	await expect(page.getByRole("region", { name: "Preview" })).toContainText(
		TITLE,
	);
	await page.getByRole("button", { name: "Add", exact: true }).click();
	await expect(
		page.getByRole("region", { name: "Added" }).getByRole("listitem"),
	).toContainText("Island News");
	await page.getByRole("button", { name: "Start reading" }).click();

	// The source's first fetch, then the article in the Stream.
	const articles = page.getByRole("region", { name: "Articles" });
	const row = articles.getByRole("link", { name: new RegExp(TITLE) });
	await expect(row).toBeVisible({ timeout: 30_000 });
	await row.click();

	// The Reader shows the article's own page, extracted by the backend. The
	// article may be opened before its extraction ends: the Reader asks again
	// when it is opened again.
	const reader = page.getByRole("article");
	await expect(reader.getByRole("heading", { name: TITLE })).toBeVisible();
	await expect(async () => {
		if (!(await reader.getByText(SENTENCE).isVisible())) await page.reload();
		await expect(reader.getByText(SENTENCE)).toBeVisible({ timeout: 2_000 });
	}).toPass({ timeout: 30_000 });

	// Opening it marked it read, on the server: after a reload the Unread
	// Stream is empty.
	await page.goto(`${feedoraUrl}/`);
	await expect(articles).toContainText("All caught up");
	await expect(row).toHaveCount(0);
});
