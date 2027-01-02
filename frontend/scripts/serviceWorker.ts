// SPDX-License-Identifier: AGPL-3.0-only

import { createHash } from "node:crypto";
import type { Plugin, Rolldown } from "vite";

export const WORKER_FILE = "sw.js";
const SOURCE = "src/features/offline/worker.ts";

type Bundle = Rolldown.OutputBundle;

// The faces every page of a Latin script uses. The others are kept once used.
const MAIN_FONT =
	/^assets\/noto-sans-latin(-ext)?-wght-(normal|italic)-[\w-]{8}\.woff2$/;
const CATALOG = /[\\/]src[\\/]locales[\\/][\w-]+\.json$/;
const NOVNC = /[\\/]node_modules[\\/]@novnc[\\/]/;
// The lists of the Chinese, Japanese and Korean fonts (styles/cjk/).
const CJK_FONTS = /^assets\/(zh-Hans|zh-Hant|ja|ko)-[\w-]{8}\.css$/;

/** What the service worker knows of the build (worker.ts, FEEDORA_BUILD). Kept
    from the start: every script and style but the other languages' and the
    signed-in browser's screen, which needs the server. */
export function buildFiles(bundle: Bundle) {
	// The page's icon, from public/.
	const files = ["/favicon.svg"];
	const languages: string[] = [];
	let entry = "";
	for (const output of Object.values(bundle)) {
		const path = `/${output.fileName}`;
		if (output.type === "asset") {
			if (CJK_FONTS.test(output.fileName)) languages.push(path);
			else if (path.endsWith(".css") || MAIN_FONT.test(output.fileName))
				files.push(path);
			continue;
		}
		if (output.fileName === WORKER_FILE) continue;
		if (output.isEntry && output.name === "index") entry = path;
		const modules = output.moduleIds;
		// English comes with the app's own code.
		if (modules.every((id) => CATALOG.test(id))) languages.push(path);
		else if (!modules.some((id) => NOVNC.test(id))) files.push(path);
	}
	if (!entry) throw new Error("the build has no main entry");
	return { entry, files: files.sort(), languages: languages.sort() };
}

// Builds the service worker as /sw.js. A browser installs it again when its
// bytes change, so it holds the names of the build's files, which change with
// their content, and a hash of index.html.
export function serviceWorker(): Plugin {
	let skip = false;
	return {
		name: "feedora-service-worker",
		enforce: "post",
		apply: "build",
		configResolved(config) {
			// The demo has no server to lose, and the e2e UI kit page no worker.
			skip =
				config.mode === "demo" ||
				typeof config.build.rolldownOptions.input === "string";
		},
		buildStart() {
			if (!skip)
				this.emitFile({ type: "chunk", id: SOURCE, fileName: WORKER_FILE });
		},
		generateBundle: {
			order: "post",
			handler(_, bundle) {
				if (skip) return;
				const worker = bundle[WORKER_FILE];
				const page = bundle["index.html"];
				if (worker?.type !== "chunk" || page?.type !== "asset")
					throw new Error("the build has no service worker or no index.html");
				// A classic script: every browser with service workers runs it.
				if (worker.imports.length || worker.exports.length)
					throw new Error(`${SOURCE} must import and export nothing`);
				const build = buildFiles(bundle);
				const id = createHash("sha256")
					.update(JSON.stringify(build))
					.update(page.source)
					.update(worker.code)
					.digest("hex")
					.slice(0, 12);
				worker.code = `const FEEDORA_BUILD=${JSON.stringify({ id, ...build })};${worker.code}`;
			},
		},
	};
}
