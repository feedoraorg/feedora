// SPDX-License-Identifier: AGPL-3.0-only

import type { Rolldown } from "vite";
import { expect, test } from "vitest";
import { buildFiles } from "./serviceWorker";

const chunk = (fileName: string, moduleIds: string[], name = "x") => ({
	type: "chunk",
	fileName,
	moduleIds,
	name,
	isEntry: name === "index",
});
const asset = (fileName: string) => ({ type: "asset", fileName });

function bundle(...outputs: { fileName: string }[]) {
	return Object.fromEntries(
		outputs.map((output) => [output.fileName, output]),
	) as unknown as Rolldown.OutputBundle;
}

const entry = chunk("assets/index-aaaaaaaa.js", ["/f/src/main.tsx"], "index");

test("the worker keeps the code, its styles and the main fonts", () => {
	const build = buildFiles(
		bundle(
			entry,
			chunk("assets/app-aaaaaaaa.js", [
				"/f/src/a.ts",
				"/f/src/locales/en.json",
			]),
			chunk("assets/vendor-aaaaaaaa.js", [
				"/f/node_modules/@novnc/novnc/core/rfb.js",
			]),
			chunk("sw.js", ["/f/src/features/offline/worker.ts"]),
			asset("assets/app-aaaaaaaa.css"),
			asset("assets/noto-sans-latin-wght-normal-aaaaaaaa.woff2"),
			asset("assets/noto-sans-thai-latin-wght-normal-aaaaaaaa.woff2"),
			asset("index.html"),
			asset("licenses.txt"),
		),
	);
	expect(build).toEqual({
		entry: "/assets/index-aaaaaaaa.js",
		files: [
			"/assets/app-aaaaaaaa.css",
			"/assets/app-aaaaaaaa.js",
			"/assets/index-aaaaaaaa.js",
			"/assets/noto-sans-latin-wght-normal-aaaaaaaa.woff2",
			"/favicon.svg",
		],
		languages: [],
	});
});

test("a language's catalog and its list of fonts are kept once used", () => {
	const build = buildFiles(
		bundle(
			entry,
			chunk("assets/ja-aaaaaaaa.js", ["/f/src/locales/ja.json"]),
			asset("assets/ja-aaaaaaaa.css"),
		),
	);
	expect(build.languages).toEqual([
		"/assets/ja-aaaaaaaa.css",
		"/assets/ja-aaaaaaaa.js",
	]);
	expect(build.files).toEqual(["/assets/index-aaaaaaaa.js", "/favicon.svg"]);
});

test("a build without its main entry is an error", () => {
	expect(() => buildFiles(bundle(asset("index.html")))).toThrow("main entry");
});
