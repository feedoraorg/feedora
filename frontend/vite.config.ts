// SPDX-License-Identifier: AGPL-3.0-only

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import type { Plugin } from "vite";
import { defineConfig } from "vitest/config";
import { entryModules } from "./scripts/chunks";
import { LICENSES_FILE, licenses } from "./scripts/licenses";
import { serviceWorker } from "./scripts/serviceWorker";
import { buildVersion } from "./scripts/version";

// The backend's version, which the status poll reports: the app offers a
// reload once the two differ. An edge image's build passes its own
// (FEEDORA_VERSION, the Dockerfile's build argument).
const pyproject = readFileSync(
	new URL("../backend/pyproject.toml", import.meta.url),
	"utf8",
);
const tag = /^version = "([^"]+)"$/m.exec(pyproject)?.[1];
if (!tag) throw new Error("backend/pyproject.toml has no version");
const version = buildVersion(process.env.FEEDORA_VERSION, tag);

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

// noVNC's client awaits a check of the browser's H.264 decoder at its module's
// top level. A top-level await anywhere in the build kept the app's shared
// modules out of their chunks, adding 19 kB gzipped to the initial JavaScript;
// the check now settles in the background instead. Only its H.264 decoder
// reads the result, which x11vnc's encodings never use.
const NOVNC_CHECK =
	"supportsWebCodecsH264Decode = await _checkWebCodecsH264DecodeSupport();";

function novncWithoutTopLevelAwait(): Plugin {
	return {
		name: "feedora-novnc-without-top-level-await",
		transform(code, id) {
			if (!/[\\/]@novnc[\\/]novnc[\\/]core[\\/]util[\\/]browser\.js$/.test(id))
				return;
			if (!code.includes(NOVNC_CHECK))
				throw new Error("noVNC's decoder check changed: see vite.config.ts");
			return code.replace(
				NOVNC_CHECK,
				"_checkWebCodecsH264DecodeSupport().then((supported) => { supportsWebCodecsH264Decode = supported; });",
			);
		},
	};
}

// `npm run build:demo` (vite build --mode demo): the demo variant, whose
// entry answers every request from recordings (demo/main.tsx, architecture
// §4). The production build never includes it.
function demoEntry(): Plugin {
	let demo = false;
	return {
		name: "feedora-demo-entry",
		configResolved(config) {
			demo = config.mode === "demo";
		},
		transformIndexHtml: {
			order: "pre",
			handler(html) {
				if (!demo) return;
				const main = '<script type="module" src="/src/main.tsx"></script>';
				if (!html.includes(main)) throw new Error("index.html: no main entry");
				return html.replace(
					main,
					'<script type="module" src="/src/demo/main.tsx"></script>',
				);
			},
		},
	};
}

const BOOT = fileURLToPath(new URL("src/app/boot.ts", import.meta.url));
const MAIN = fileURLToPath(new URL("src/main.tsx", import.meta.url));

export default defineConfig({
	plugins: [
		react(),
		bootEntry(),
		demoEntry(),
		novncWithoutTopLevelAwait(),
		licenses(),
		serviceWorker(),
	],
	define: { "import.meta.env.FEEDORA_VERSION": JSON.stringify(version) },
	server: {
		// The backend's default listen port (FEEDORA_PORT).
		// `ws`: the sign-in's view is a WebSocket.
		proxy: { "/api": { target: "http://127.0.0.1:7755", ws: true } },
	},
	build: {
		// scripts/budgets.ts reads the manifest to find the initial files.
		manifest: true,
		// The licenses of what the build includes, which ask to travel with it.
		license: { fileName: LICENSES_FILE },
		// The CSP's font-src 'self' blocks data: URLs, so small font slices stay
		// files instead of being inlined into the CSS.
		assetsInlineLimit: (file) => (file.endsWith(".woff2") ? false : undefined),
		rolldownOptions: {
			input: { index: "index.html", boot: "src/app/boot.ts" },
			output: {
				// The main entry's code that loads at once goes in one chunk with the
				// library parts it uses. Left to rolldown (1.5), it was spread over
				// about 70 small chunks shared with on-demand code, adding 34 kB
				// gzipped to the initial JavaScript. The boot entry keeps its own
				// small chunk, which starts the first requests early. Libraries
				// that only on-demand code uses get chunks of their own, which
				// load with that code, split by the code that uses them
				// (entriesAware): in one chunk, the React Aria parts only Settings
				// uses (Select) added 6 kB gzipped to the initial JavaScript.
				codeSplitting: {
					groups: [
						{ name: "boot", test: (id) => id === BOOT, priority: 2 },
						{
							name: "marked",
							test: /[\\/]node_modules[\\/]marked[\\/]/,
							priority: 1,
						},
						{ name: entryModules(MAIN, BOOT) },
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
