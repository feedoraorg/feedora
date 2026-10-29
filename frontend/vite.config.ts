import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
	plugins: [react()],
	server: {
		// The backend's default listen port (FEEDORA_PORT).
		proxy: { "/api": "http://127.0.0.1:8080" },
	},
	build: {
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
		include: ["src/**/*.test.ts"],
	},
});
