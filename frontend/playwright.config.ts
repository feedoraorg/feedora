import { defineConfig, devices } from "@playwright/test";

// Not the backend's default (8080), so a running `feedora dev` doesn't clash.
const PORT = 8081;
const URL = `http://127.0.0.1:${PORT}`;

export default defineConfig({
	testDir: "e2e",
	forbidOnly: !!process.env.CI,
	reporter: process.env.CI ? "github" : "list",
	use: { baseURL: URL },
	projects: [
		{
			name: "desktop",
			use: { ...devices["Desktop Chrome"] },
			testIgnore: "lighthouse.spec.ts",
		},
		{
			name: "phone",
			use: { ...devices["Pixel 7"] },
			testIgnore: "lighthouse.spec.ts",
		},
		// Lighthouse emulates the devices itself, and runs after the other
		// projects so that no other test competes for the CPU.
		{
			name: "lighthouse",
			testMatch: "lighthouse.spec.ts",
			dependencies: ["desktop", "phone"],
		},
	],
	// The tests run against the backend serving a fresh build, as the image does,
	// so they see the real headers (the CSP) and routes. Each run starts on an
	// empty data folder.
	webServer: {
		command: [
			"npm run build",
			"rm -rf ../backend/feedora/static",
			"cp -R dist ../backend/feedora/static",
			// The UI kit test page (ui-kit.spec.ts), added next to the app.
			"npx vite build --config e2e/ui-kit/vite.config.ts --outDir $PWD/../backend/feedora/static --emptyOutDir false",
			"cd ../backend",
			"FEEDORA_DATA_DIR=$(mktemp -d) exec uv run feedora serve",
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
