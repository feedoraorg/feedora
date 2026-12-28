// SPDX-License-Identifier: AGPL-3.0-only

import { execFileSync, spawn } from "node:child_process";
import { chromium, expect, test } from "@playwright/test";
import lighthouse from "lighthouse";
import * as constants from "lighthouse/core/config/constants.js";
import desktopConfig from "lighthouse/core/config/desktop-config.js";
import { DATA_DIR } from "./server";

// Lab loading check (architecture §14), on a home or VPN network as Feedora is
// used: the desktop preset, and the mobile preset (its screen and 4× slower
// CPU) with the desktop preset's network instead of slow 4G.
const { desktopDense4G, mobileSlow4G } = constants.throttling;
const mobileConfig = {
	extends: "lighthouse:default",
	settings: {
		throttling: {
			...desktopDense4G,
			cpuSlowdownMultiplier: mobileSlow4G.cpuSlowdownMultiplier,
		},
	},
};
const PRESETS = { mobile: mobileConfig, desktop: desktopConfig };

// The pages and the presets each runs in. Add the reader as it ships.
const RUNS: { path: string; presets: (keyof typeof PRESETS)[] }[] = [
	{ path: "/", presets: ["mobile", "desktop"] },
	// A phone opens on the menu, a wide screen on the first section: Sources &
	// filters, the heaviest, is measured there instead.
	{ path: "/settings", presets: ["mobile"] },
	{ path: "/settings#sources", presets: ["desktop"] },
];

// Lighthouse reports times in milliseconds. LCP: the home-network aim.
const LIMITS = { performance: 0.9, lcp: 1500, tbt: 200, cls: 0.1 };

// The pages are measured signed in, with a source: without a session they
// would open setup, without a source the first launch's page. Both are made
// in the server's database, since the setup code is only in its log. The other
// tests mock the API and don't see them.
const SIGN_IN = `
import sys
from datetime import UTC, datetime
from pathlib import Path

from feedora.auth.accounts import create_account
from feedora.auth.passwords import hash_password
from feedora.auth.sessions import create_session
from feedora.core.db import db_time, open_database, transaction

db = open_database(Path(sys.argv[1]))
now = datetime.now(UTC)
with transaction(db.writer):
    row = db.writer.execute("SELECT id FROM users").fetchone()
    user = row[0] if row else create_account(
        db.writer, "Reader", hash_password("feedora at home"), "admin", now
    )
    if not db.writer.execute("SELECT 1 FROM sources").fetchone():
        # Paused, so the server doesn't fetch it: the stream, not the first
        # launch's page, is measured.
        db.writer.execute(
            "INSERT INTO sources (kind, url, title, status, created_at)"
            " VALUES ('rss', 'https://feedora.example.com/feed', 'Example',"
            " 'paused', ?)",
            (db_time(now),),
        )
    print(create_session(db.writer, user, now))
db.reader.close()
db.writer.close()
`;

function sessionCookie(): string {
	const token = execFileSync("uv", ["run", "python", "-c", SIGN_IN, DATA_DIR], {
		cwd: new URL("../../backend", import.meta.url),
		encoding: "utf8",
	}).trim();
	return `feedora_session=${token}`;
}

// Lighthouse drives its own Chromium through a DevTools port, so the test
// starts Playwright's full Chromium (new headless mode, as Lighthouse expects,
// not the headless shell) directly. Chromium prints the port it picked. Its
// helper processes can still write to the profile after it exits, so the
// profile stays in the test's output folder, which Playwright clears.
async function launchChromium(profile: string): Promise<{
	port: number;
	close: () => Promise<void>;
}> {
	const chrome = spawn(
		chromium.executablePath(),
		[
			"--headless",
			"--remote-debugging-port=0",
			`--user-data-dir=${profile}`,
			"--no-first-run",
			"--no-default-browser-check",
			// Playwright's default too: the sandbox fails when running as root.
			"--no-sandbox",
		],
		{ stdio: ["ignore", "ignore", "pipe"] },
	);
	const exited = new Promise((resolve) => {
		chrome.once("exit", resolve);
		chrome.once("error", resolve);
	});
	const close = async () => {
		chrome.kill();
		await exited;
	};
	let stderr = "";
	const port = await new Promise<number>((resolve, reject) => {
		chrome.stderr.on("data", (data: Buffer) => {
			stderr += data;
			const match = /DevTools listening on ws:\/\/[^:]+:(\d+)\//.exec(stderr);
			if (match?.[1]) resolve(Number(match[1]));
		});
		chrome.once("error", reject);
		chrome.once("exit", () => reject(new Error(`Chromium exited: ${stderr}`)));
	}).catch(async (error) => {
		await close();
		throw error;
	});
	return { port, close };
}

type Audits = NonNullable<
	Awaited<ReturnType<typeof lighthouse>>
>["lhr"]["audits"];

/** Lighthouse's long tasks, longest first: their script and duration. */
function longTasks(audits: Audits): string {
	const details = audits["long-tasks"]?.details;
	// The audit's table rows: a script's URL, the task's duration and start.
	const items = (details && "items" in details ? details.items : []) as {
		url?: string;
		duration?: number;
		startTime?: number;
	}[];
	const lines = items.map(
		({ url, duration = 0, startTime = 0 }) =>
			`  ${Math.round(duration)} ms at ${Math.round(startTime)} ms: ${url}`,
	);
	return ["Long tasks:", ...lines].join("\n");
}

let cookie = "";
test.beforeAll(() => {
	cookie = sessionCookie();
});

for (const { path, presets } of RUNS) {
	for (const preset of presets) {
		test(`${path} loads fast (${preset})`, async ({ baseURL }) => {
			test.setTimeout(120_000);
			const { port, close } = await launchChromium(
				test.info().outputPath("chromium-profile"),
			);
			try {
				const result = await lighthouse(
					new URL(path, baseURL).href,
					{
						port,
						onlyCategories: ["performance"],
						logLevel: "error",
						extraHeaders: { Cookie: cookie },
					},
					PRESETS[preset],
				);
				if (!result) throw new Error("Lighthouse returned no result");
				const { categories, audits, runtimeError } = result.lhr;
				expect(runtimeError).toBeUndefined();
				const measured = {
					performance: categories.performance?.score ?? 0,
					lcp: audits["largest-contentful-paint"]?.numericValue ?? Infinity,
					tbt: audits["total-blocking-time"]?.numericValue ?? Infinity,
					cls: audits["cumulative-layout-shift"]?.numericValue ?? Infinity,
				};
				// The runner's CPU speed, which the simulated slowdown multiplies.
				const { benchmarkIndex } = result.lhr.environment;
				console.log(
					`${path} (${preset}): ${JSON.stringify(measured)}, benchmark ${Math.round(benchmarkIndex)}`,
				);
				expect
					.soft(measured.performance)
					.toBeGreaterThanOrEqual(LIMITS.performance);
				expect.soft(measured.lcp).toBeLessThanOrEqual(LIMITS.lcp);
				expect.soft(measured.tbt).toBeLessThanOrEqual(LIMITS.tbt);
				// What blocked the page, to tell a slow runner from slow code.
				if (measured.tbt > LIMITS.tbt) console.log(longTasks(audits));
				expect.soft(measured.cls).toBeLessThanOrEqual(LIMITS.cls);
			} finally {
				await close();
			}
		});
	}
}
