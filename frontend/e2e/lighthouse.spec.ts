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
	{ path: "/settings", presets: ["mobile", "desktop"] },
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
        db.writer, "Reader", hash_password("Feedora1"), "admin", now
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

let cookie = "";
test.beforeAll(() => {
	cookie = sessionCookie();
});

type Metrics = typeof LIMITS;

// One run is noisy on shared CI runners (the phone TBT of one build ranges
// from 100 to 400 ms), so each check runs RUNS_PER_CHECK times, each in a fresh
// Chromium, and judges the median of each metric.
const RUNS_PER_CHECK = 3;

async function measure(
	url: string,
	preset: keyof typeof PRESETS,
	profile: string,
): Promise<Metrics> {
	const { port, close } = await launchChromium(profile);
	try {
		const result = await lighthouse(
			url,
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
		return {
			performance: categories.performance?.score ?? 0,
			lcp: audits["largest-contentful-paint"]?.numericValue ?? Infinity,
			tbt: audits["total-blocking-time"]?.numericValue ?? Infinity,
			cls: audits["cumulative-layout-shift"]?.numericValue ?? Infinity,
		};
	} finally {
		await close();
	}
}

// For the messages. Three decimals: enough for the score and CLS, and for
// times in milliseconds.
function round(value: number): number {
	return Math.round(value * 1000) / 1000;
}

function median(values: number[]): number {
	const sorted = values.toSorted((a, b) => a - b);
	return sorted[Math.floor(sorted.length / 2)] ?? Infinity;
}

for (const { path, presets } of RUNS) {
	for (const preset of presets) {
		test(`${path} loads fast (${preset})`, async ({ baseURL }) => {
			test.setTimeout(RUNS_PER_CHECK * 90_000);
			const url = new URL(path, baseURL).href;
			const runs: Metrics[] = [];
			for (let run = 1; run <= RUNS_PER_CHECK; run++) {
				const profile = test.info().outputPath(`chromium-profile-${run}`);
				runs.push(await measure(url, preset, profile));
			}
			for (const metric of Object.keys(LIMITS) as (keyof Metrics)[]) {
				const readings = runs.map((measured) => measured[metric]);
				const value = median(readings);
				const message = `${path} (${preset}) ${metric}: median ${round(value)} of ${readings.map(round).join(", ")}`;
				console.log(message);
				// The score is a floor; the times and the layout shift are ceilings.
				if (metric === "performance") {
					expect.soft(value, message).toBeGreaterThanOrEqual(LIMITS[metric]);
				} else {
					expect.soft(value, message).toBeLessThanOrEqual(LIMITS[metric]);
				}
			}
		});
	}
}
