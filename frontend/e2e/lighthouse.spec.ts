import { spawn } from "node:child_process";
import { chromium, expect, test } from "@playwright/test";
import lighthouse from "lighthouse";
import desktopConfig from "lighthouse/core/config/desktop-config.js";

// Lab loading check (architecture §14). Lighthouse's default config is the
// mobile preset.
const PRESETS = { mobile: undefined, desktop: desktopConfig };

// The pages and the presets each runs in. On a phone, `/` shows only the empty
// list pane, which paints nothing Lighthouse can measure (NO_FCP), so it gets
// the mobile run when the list ships. Add the reader as it ships.
const RUNS: { path: string; presets: (keyof typeof PRESETS)[] }[] = [
	{ path: "/", presets: ["desktop"] },
	{ path: "/settings", presets: ["mobile", "desktop"] },
];

// Lighthouse reports times in milliseconds.
const LIMITS = { performance: 0.9, lcp: 2500, tbt: 200, cls: 0.1 };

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
					{ port, onlyCategories: ["performance"], logLevel: "error" },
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
				console.log(`${path} (${preset}): ${JSON.stringify(measured)}`);
				expect
					.soft(measured.performance)
					.toBeGreaterThanOrEqual(LIMITS.performance);
				expect.soft(measured.lcp).toBeLessThanOrEqual(LIMITS.lcp);
				expect.soft(measured.tbt).toBeLessThanOrEqual(LIMITS.tbt);
				expect.soft(measured.cls).toBeLessThanOrEqual(LIMITS.cls);
			} finally {
				await close();
			}
		});
	}
}
