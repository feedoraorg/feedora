// SPDX-License-Identifier: AGPL-3.0-only

/// <reference types="node" />
// Checks the gzipped size of the initial JavaScript and CSS against the
// budgets. Run after `vite build`: `npm run budgets`, or
// `node scripts/budgets.ts <dist>` for another build folder.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { constants, gzipSync } from "node:zlib";

// Bytes, gzipped. 1 kB = 1000 bytes, as Vite reports sizes.
export const budgets = { js: 250_000, css: 30_000 };

export type Sizes = { js: number; css: number };

// The part of Vite's `.vite/manifest.json` the check needs.
type Chunk = {
	file: string;
	isEntry?: boolean;
	imports?: string[];
	dynamicImports?: string[];
	css?: string[];
};
export type Manifest = Record<string, Chunk>;

// The files a first page load needs: every entry chunk, the chunks it imports
// statically, and their CSS. Dynamic imports load on demand, so they don't
// count.
export function initialFiles(manifest: Manifest): string[] {
	const files = new Set<string>();
	const visit = (key: string) => {
		const chunk = manifest[key];
		if (!chunk) throw new Error(`${key} is missing from the manifest`);
		if (files.has(chunk.file)) return;
		files.add(chunk.file);
		for (const css of chunk.css ?? []) files.add(css);
		for (const imported of chunk.imports ?? []) visit(imported);
	};
	for (const [key, chunk] of Object.entries(manifest)) {
		// The service worker is no part of a page.
		if (chunk.isEntry && chunk.file !== "sw.js") visit(key);
	}
	return [...files].sort();
}

export function gzipSize(content: Buffer): number {
	return gzipSync(content, { level: constants.Z_BEST_COMPRESSION }).length;
}

export function measure(dist: string): Sizes {
	const manifest: Manifest = JSON.parse(
		readFileSync(join(dist, ".vite", "manifest.json"), "utf8"),
	);
	const sizes = { js: 0, css: 0 };
	for (const file of initialFiles(manifest)) {
		const size = gzipSize(readFileSync(join(dist, file)));
		if (file.endsWith(".js")) sizes.js += size;
		else if (file.endsWith(".css")) sizes.css += size;
	}
	return sizes;
}

// One line per kind, and whether every kind is within its budget.
export function report(sizes: Sizes): { lines: string[]; ok: boolean } {
	const kB = (bytes: number) => `${(bytes / 1000).toFixed(1)} kB`;
	let ok = true;
	const lines = (["js", "css"] as const).map((kind) => {
		const over = sizes[kind] > budgets[kind];
		if (over) ok = false;
		const status = over ? "over budget" : "ok";
		return `${kind.toUpperCase()}: ${kB(sizes[kind])} of ${kB(budgets[kind])} gzipped, ${status}`;
	});
	return { lines, ok };
}

if (import.meta.main) {
	const dist = process.argv[2] ?? join(import.meta.dirname, "..", "dist");
	const { lines, ok } = report(measure(dist));
	for (const line of lines) console.log(line);
	if (!ok) process.exitCode = 1;
}
