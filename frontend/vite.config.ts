import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
	plugins: [react()],
	server: {
		// The backend's default listen port (FEEDORA_PORT).
		proxy: { "/api": "http://127.0.0.1:8080" },
	},
	build: {
		// scripts/budgets.ts reads the manifest to find the initial files.
		manifest: true,
		// The CSP's font-src 'self' blocks data: URLs, so small font slices stay
		// files instead of being inlined into the CSS.
		assetsInlineLimit: (file) => (file.endsWith(".woff2") ? false : undefined),
		rolldownOptions: {
			output: {
				// Libraries change less often than the app, so they get their own
				// long-cached chunk.
				codeSplitting: {
					groups: [{ name: "vendor", test: /[\\/]node_modules[\\/]/ }],
				},
			},
		},
	},
	test: {
		include: ["src/**/*.test.ts", "scripts/**/*.test.ts"],
		// tokens.test.ts reads tokens.css as text.
		css: { include: /tokens\.css/ },
	},
});
