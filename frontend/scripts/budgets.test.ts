// SPDX-License-Identifier: AGPL-3.0-only

import { spawnSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import {
	mkdirSync,
	mkdtempSync,
	readFileSync,
	rmSync,
	writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterAll, describe, expect, test } from "vitest";
import {
	budgets,
	gzipSize,
	initialFiles,
	type Manifest,
	measure,
	report,
} from "./budgets";

const manifest: Manifest = {
	"index.html": {
		file: "assets/index.js",
		isEntry: true,
		imports: ["_vendor.js", "_runtime.js"],
		dynamicImports: ["src/features/settings/Settings.tsx"],
		css: ["assets/index.css"],
	},
	"_vendor.js": { file: "assets/vendor.js", imports: ["_runtime.js"] },
	"_runtime.js": { file: "assets/runtime.js" },
	"src/features/settings/Settings.tsx": {
		file: "assets/Settings.js",
		imports: ["_vendor.js"],
		css: ["assets/Settings.css"],
	},
};

// A build folder with the manifest above and random, so incompressible, files
// of the given sizes.
const dirs: string[] = [];
afterAll(() => {
	for (const dir of dirs) rmSync(dir, { recursive: true });
});

function dist(sizes: Record<string, number>): string {
	const dir = mkdtempSync(join(tmpdir(), "feedora-budgets-"));
	dirs.push(dir);
	mkdirSync(join(dir, ".vite"));
	mkdirSync(join(dir, "assets"));
	writeFileSync(join(dir, ".vite", "manifest.json"), JSON.stringify(manifest));
	for (const [file, size] of Object.entries(sizes)) {
		writeFileSync(join(dir, file), randomBytes(size));
	}
	return dir;
}

const small = {
	"assets/index.js": 1000,
	"assets/vendor.js": 2000,
	"assets/runtime.js": 300,
	"assets/index.css": 500,
	"assets/Settings.js": 400_000,
	"assets/Settings.css": 400_000,
};

describe("initialFiles", () => {
	test("follows static imports from the entries and skips dynamic ones", () => {
		expect(initialFiles(manifest)).toEqual([
			"assets/index.css",
			"assets/index.js",
			"assets/runtime.js",
			"assets/vendor.js",
		]);
	});

	test("refuses an import the manifest doesn't list", () => {
		expect(() =>
			initialFiles({
				"index.html": { file: "a.js", isEntry: true, imports: ["_gone.js"] },
			}),
		).toThrow("_gone.js is missing from the manifest");
	});
});

describe("measure", () => {
	test("sums the gzipped size of the initial files by kind", () => {
		const dir = dist(small);
		const read = (file: string) => gzipSize(readFileSync(join(dir, file)));
		expect(measure(dir)).toEqual({
			js:
				read("assets/index.js") +
				read("assets/vendor.js") +
				read("assets/runtime.js"),
			css: read("assets/index.css"),
		});
	});
});

describe("report", () => {
	test("passes at the budgets", () => {
		expect(report(budgets)).toEqual({
			lines: [
				"JS: 250.0 kB of 250.0 kB gzipped, ok",
				"CSS: 30.0 kB of 30.0 kB gzipped, ok",
			],
			ok: true,
		});
	});

	test("fails one byte over a budget", () => {
		const { lines, ok } = report({ js: 1000, css: budgets.css + 1 });
		expect(ok).toBe(false);
		expect(lines).toEqual([
			"JS: 1.0 kB of 250.0 kB gzipped, ok",
			"CSS: 30.0 kB of 30.0 kB gzipped, over budget",
		]);
	});
});

describe("the script", () => {
	const run = (dir: string) =>
		spawnSync("node", [join(import.meta.dirname, "budgets.ts"), dir], {
			encoding: "utf8",
		});

	test("exits cleanly within the budgets", () => {
		const { status, stdout } = run(dist(small));
		expect(status).toBe(0);
		expect(stdout).toMatch(/^JS: .* ok\nCSS: .* ok\n$/);
	});

	test("exits with an error over a budget", () => {
		const { status, stdout } = run(
			dist({ ...small, "assets/vendor.js": budgets.js }),
		);
		expect(status).toBe(1);
		expect(stdout).toMatch(/^JS: .* over budget$/m);
	});
});
