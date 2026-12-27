// SPDX-License-Identifier: AGPL-3.0-only

/// <reference types="node" />
// React Aria injects a few fixed <style> blocks, which the CSP allows by their
// SHA-256 hashes (backend/feedora/app.py). This finds every block in the
// installed React Aria and checks that the CSP lists exactly their hashes, so
// an update that changes them fails here rather than in a browser.
import { createHash } from "node:crypto";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test } from "vitest";

const frontend = join(import.meta.dirname, "..", "..");
const packages = ["react-aria", "react-aria-components"].map((name) =>
	join(frontend, "node_modules", name, "dist"),
);
const appPy = join(frontend, "..", "backend", "feedora", "app.py");

// The text of each `style.textContent = `…`.trim()` in a module, with its
// `${name}` placeholders filled from the module's `name = '…'` constants. A
// style element written any other way fails, so none goes unnoticed.
function injectedStyles(file: string): string[] {
	const source = readFileSync(file, "utf8");
	const created = source.match(/createElement\(['"]style['"]\)/g)?.length ?? 0;
	const blocks = source.matchAll(
		/createElement\(['"]style['"]\)[\s\S]*?\.textContent = `([\s\S]*?)`\.trim\(\)/g,
	);
	const styles = [...blocks].map(([, template = ""]) =>
		template
			.replace(/\$\{([^}]+)\}/g, (_, name: string) => {
				const escaped = name.trim().replaceAll("$", "\\$");
				const value = new RegExp(`${escaped} = '([^']*)'`).exec(source)?.[1];
				if (value === undefined) throw new Error(`${name} is not a constant`);
				return value;
			})
			.trim(),
	);
	if (styles.length !== created)
		throw new Error(`${file} creates a style element this test can't read`);
	return styles;
}

function moduleFiles(dir: string): string[] {
	return readdirSync(dir, { recursive: true, encoding: "utf8" })
		.filter((file) => file.endsWith(".mjs"))
		.map((file) => join(dir, file));
}

test("the CSP allows exactly the style blocks React Aria injects", () => {
	const styles = packages.flatMap(moduleFiles).flatMap(injectedStyles);
	const hashes = styles.map(
		(style) => `sha256-${createHash("sha256").update(style).digest("base64")}`,
	);
	const allowed = [
		...readFileSync(appPy, "utf8").matchAll(/'(sha256-[\w+/=]+)'/g),
	].map(([, hash]) => hash);

	expect(styles.length).toBeGreaterThan(0);
	expect(allowed.sort()).toEqual(hashes.sort());
});

// The demo's policy is the server's, written out in the file Pages reads.
test("the demo's headers carry the server's policy", () => {
	const app = readFileSync(appPy, "utf8");
	const headers = readFileSync(
		join(frontend, "demo-static", "_headers"),
		"utf8",
	);
	const listed = [
		...app.matchAll(/'(sha256-[\w+/=]+)'|"(https:\/\/[^"]+)",/g),
	].map(([, hash, host]) => hash ?? host);
	expect(listed.length).toBeGreaterThan(2);
	for (const item of listed) expect(headers).toContain(item);
	expect(headers).toContain("Strict-Transport-Security");
	expect(headers).toContain("Referrer-Policy: no-referrer");
	expect(headers).toContain("X-Robots-Tag: noindex");
	expect(
		readFileSync(join(frontend, "demo-static", "robots.txt"), "utf8"),
	).toContain("Disallow: /");
	// The demo serves every picture and file itself.
	expect(headers).not.toMatch(/(img|media)-src[^;]* https:/);
});
