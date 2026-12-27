// SPDX-License-Identifier: AGPL-3.0-only

import { defineConfig, devices } from "@playwright/test";
import { DATA_DIR, PORT } from "./e2e/server";

const URL = `http://127.0.0.1:${PORT}`;

// The checks that time the app, in projects of their own.
const SOLO = ["interactions.spec.ts", "lighthouse.spec.ts"];

// Their readings vary with the speed of the shared CI runner, so a failed
// check runs once more and fails only if that run fails too.
const TIMING_RETRIES = 1;

// On CI a failed functional test runs once more, so that one flake doesn't
// fail the run and cost a re-run of its whole job. The GitHub reporter still
// lists a test that passed only on its retry as flaky, and a flaky test is
// fixed (architecture §18). Locally nothing is retried, so a flake shows.
const FUNCTIONAL_RETRIES = process.env.CI ? 1 : 0;

export default defineConfig({
	testDir: "e2e",
	forbidOnly: !!process.env.CI,
	// Two at a time on CI's 2 cores: the tests mostly wait for the browser.
	// The checks that time the app still run alone: after the others here, in
	// a job of their own steps on CI (--no-deps --workers=1).
	workers: 2,
	reporter: process.env.CI ? "github" : "list",
	// The time zone of every test browser, whatever the machine's: the test server
	// runs in UTC, and a self-hosted runner may be set to its own zone.
	use: { baseURL: URL, timezoneId: "UTC" },
	projects: [
		{
			name: "desktop",
			use: { ...devices["Desktop Chrome"] },
			testIgnore: SOLO,
			retries: FUNCTIONAL_RETRIES,
		},
		{
			name: "phone",
			use: { ...devices["Pixel 7"] },
			// The real-backend flow starts a server of its own: once is enough.
			testIgnore: [...SOLO, "real-backend.spec.ts"],
			retries: FUNCTIONAL_RETRIES,
		},
		// The checks that time the app run after the other tests, one at a time,
		// so that no other test competes for the CPU: the interaction checks on
		// each device, then Lighthouse, which emulates the devices itself.
		{
			name: "desktop interactions",
			use: { ...devices["Desktop Chrome"] },
			testMatch: "interactions.spec.ts",
			dependencies: ["desktop", "phone"],
			retries: TIMING_RETRIES,
		},
		{
			name: "phone interactions",
			use: { ...devices["Pixel 7"] },
			testMatch: "interactions.spec.ts",
			dependencies: ["desktop interactions"],
			retries: TIMING_RETRIES,
		},
		{
			name: "lighthouse",
			testMatch: "lighthouse.spec.ts",
			dependencies: ["phone interactions"],
			retries: TIMING_RETRIES,
		},
	],
	// The tests run against the backend serving a fresh build, as the image does,
	// so they see the real headers (the CSP) and routes. Each run starts on an
	// empty data folder, with no account.
	webServer: {
		command: [
			"npm run build",
			"rm -rf ../backend/feedora/static",
			"cp -R dist ../backend/feedora/static",
			// The UI kit test page (ui-kit.spec.ts), added next to the app.
			"npx vite build --config e2e/ui-kit/vite.config.ts --outDir $PWD/../backend/feedora/static --emptyOutDir false",
			"cd ../backend",
			`rm -rf ${DATA_DIR}`,
			`FEEDORA_DATA_DIR=${DATA_DIR} exec uv run feedora serve`,
		].join(" && "),
		url: `${URL}/healthz`,
		env: {
			FEEDORA_PUBLIC_URL: URL,
			FEEDORA_HOST: "127.0.0.1",
			FEEDORA_PORT: String(PORT),
		},
		timeout: 120_000,
	},
});
