import { readFileSync } from "node:fs";
import react from "@vitejs/plugin-react";
import type { Plugin } from "vite";
import { defineConfig } from "vitest/config";
import { packageVersion } from "./scripts/version";

// The backend's version, which the status poll reports: the app offers a
// reload once the two differ.
const pyproject = readFileSync(
	new URL("../backend/pyproject.toml", import.meta.url),
	"utf8",
);
const tag = /^version = "([^"]+)"$/m.exec(pyproject)?.[1];
if (!tag) throw new Error("backend/pyproject.toml has no version");
const version = packageVersion(tag);

// app/boot.ts starts the first requests while the main entry's modules load,
// so it is an entry of its own, first in the page. Vite would merge a second
// script of index.html into the main entry, so this adds it.
function bootEntry(): Plugin {
	return {
		name: "feedora-boot-entry",
		transformIndexHtml: {
			order: "post",
			handler(_, { path, bundle }) {
				// Not on the e2e UI kit page.
				if (path !== "/index.html") return;
				let src = "/src/app/boot.ts";
				if (bundle) {
					const chunk = Object.values(bundle).find(
						(output) => output.type === "chunk" && output.name === "boot",
					);
					if (!chunk) throw new Error("the build has no boot chunk");
					src = `/${chunk.fileName}`;
				}
				// async: it runs once loaded, without waiting for the page.
				const attrs = { type: "module", async: true, crossorigin: true, src };
				return [{ tag: "script", attrs, injectTo: "head-prepend" }];
			},
		},
	};
}

export default defineConfig({
	plugins: [react(), bootEntry()],
	define: { "import.meta.env.FEEDORA_VERSION": JSON.stringify(version) },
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
			input: { index: "index.html", boot: "src/app/boot.ts" },
			output: {
				// Libraries change less often than the app, so they get their own
				// long-cached chunks. A library that only on-demand code uses gets a
				// chunk of its own, which loads with that code. Library modules are
				// split by the code that uses them (entriesAware): in one chunk, the
				// React Aria parts only Settings uses (Select) added 6 kB gzipped
				// to the initial JavaScript.
				codeSplitting: {
					groups: [
						{
							name: "marked",
							test: /[\\/]node_modules[\\/]marked[\\/]/,
							priority: 1,
						},
						{
							name: "vendor",
							test: /[\\/]node_modules[\\/]/,
							entriesAware: true,
						},
					],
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
