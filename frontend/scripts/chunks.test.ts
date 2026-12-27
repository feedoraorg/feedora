// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import { entryModules, type ModuleGraph, staticImports } from "./chunks";

// main imports a and the boot entry; a imports a library and b; c is only
// imported dynamically, so the graph has no static edge to it.
const IMPORTS: Record<string, string[]> = {
	"/src/main.tsx": ["/src/a.ts", "/src/app/boot.ts"],
	"/src/a.ts": ["/node_modules/lib/index.js", "/src/b.ts", "/src/a.ts"],
	"/src/b.ts": [],
	"/src/app/boot.ts": ["/src/bootOnly.ts"],
	"/src/bootOnly.ts": [],
	"/src/c.ts": ["/src/b.ts"],
	"/node_modules/lib/index.js": [],
};
const graph: ModuleGraph = {
	getModuleInfo: (id) =>
		id in IMPORTS ? { importedIds: IMPORTS[id] ?? [] } : null,
};

test("the main entry's static imports are followed, not past the boot entry", () => {
	expect([
		...staticImports(graph, "/src/main.tsx", "/src/app/boot.ts"),
	]).toEqual([
		"/src/main.tsx",
		"/src/a.ts",
		"/node_modules/lib/index.js",
		"/src/b.ts",
	]);
});

test("only the app's own modules that load at once go in the app chunk", () => {
	const name = entryModules("/src/main.tsx", "/src/app/boot.ts");
	expect(name("/src/main.tsx", graph)).toBe("app");
	expect(name("/src/b.ts", graph)).toBe("app");
	expect(name("/src/c.ts", graph)).toBeNull();
	expect(name("/src/app/boot.ts", graph)).toBeNull();
	expect(name("/src/bootOnly.ts", graph)).toBeNull();
	expect(name("/node_modules/lib/index.js", graph)).toBeNull();
});

test("a module missing from the graph is not followed", () => {
	const missing: ModuleGraph = { getModuleInfo: () => null };
	expect([
		...staticImports(missing, "/src/main.tsx", "/src/app/boot.ts"),
	]).toEqual(["/src/main.tsx"]);
});
