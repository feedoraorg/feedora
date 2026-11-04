/// <reference types="node" />
// Checks the icon files in public/, the web app manifest and the links to them
// in index.html.
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, test } from "vitest";
import tokens from "../styles/tokens.css?raw";

const frontend = join(import.meta.dirname, "..", "..");
const publicDir = join(frontend, "public");
const indexHtml = readFileSync(join(frontend, "index.html"), "utf8");

// Width and height from a PNG's IHDR chunk, which always comes first.
function pngSize(bytes: Buffer): [number, number] {
	expect(bytes.subarray(1, 4).toString("latin1")).toBe("PNG");
	expect(bytes.subarray(12, 16).toString("latin1")).toBe("IHDR");
	return [bytes.readUInt32BE(16), bytes.readUInt32BE(20)];
}

// The images inside an ICO file, as [width, height, PNG bytes].
function icoImages(bytes: Buffer): [number, number, Buffer][] {
	expect([bytes.readUInt16LE(0), bytes.readUInt16LE(2)]).toEqual([0, 1]);
	const count = bytes.readUInt16LE(4);
	return Array.from({ length: count }, (_, i) => {
		const entry = 6 + 16 * i;
		const size = bytes.readUInt32LE(entry + 8);
		const offset = bytes.readUInt32LE(entry + 12);
		const image = bytes.subarray(offset, offset + size);
		return [bytes[entry] || 256, bytes[entry + 1] || 256, image];
	});
}

const pngs = {
	"apple-touch-icon.png": 180,
	"icon-192.png": 192,
	"icon-512.png": 512,
	"icon-maskable-512.png": 512,
};

describe("app icons", () => {
	test.each(Object.entries(pngs))("%s is %i px square", (name, size) => {
		const bytes = readFileSync(join(publicDir, name));
		expect(pngSize(bytes)).toEqual([size, size]);
	});

	test("favicon.ico holds 16 and 32 px PNGs", () => {
		const images = icoImages(readFileSync(join(publicDir, "favicon.ico")));
		expect(images.map(([w, h]) => [w, h])).toEqual([
			[16, 16],
			[32, 32],
		]);
		for (const [w, h, png] of images) expect(pngSize(png)).toEqual([w, h]);
	});

	test("every icon link in index.html points to a public file", () => {
		const links = [...indexHtml.matchAll(/<link\b[^>]*>/g)].map((m) => m[0]);
		const hrefs = links
			.filter((link) => /\brel="[^"]*icon[^"]*"/.test(link))
			.map((link) => /\bhref="\/?([^"]+)"/.exec(link)?.[1]);
		expect(hrefs).toEqual([
			"favicon.ico",
			"favicon.svg",
			"apple-touch-icon.png",
		]);
		const files = readdirSync(publicDir);
		for (const href of hrefs) expect(files).toContain(href);
	});
});

type ManifestIcon = {
	src: string;
	sizes: string;
	type: string;
	purpose: string;
};

const manifest = JSON.parse(
	readFileSync(join(publicDir, "manifest.webmanifest"), "utf8"),
);

// The light and dark values of --color-bg, the color behind the whole app.
const [, lightBg, darkBg] =
	/--color-bg:\s*light-dark\((#[0-9a-f]{6}),\s*(#[0-9a-f]{6})\);/.exec(
		tokens,
	) ?? [];

describe("web app manifest", () => {
	test("is linked from index.html", () => {
		expect(indexHtml).toContain(
			'<link rel="manifest" href="/manifest.webmanifest" />',
		);
	});

	test("opens the app standalone at the URL it is served from", () => {
		expect(manifest).toMatchObject({
			name: "Feedora",
			short_name: "Feedora",
			start_url: "/",
			scope: "/",
			display: "standalone",
		});
	});

	test("takes its colors from the light theme's background", () => {
		expect(manifest.background_color).toBe(lightBg);
		expect(manifest.theme_color).toBe(lightBg);
	});

	// app/boot.ts finds them by data-scheme when a theme is pinned.
	test("index.html sets the theme color of both themes", () => {
		for (const [scheme, color] of [
			["light", lightBg],
			["dark", darkBg],
		]) {
			expect(indexHtml).toContain(
				`<meta name="theme-color" data-scheme="${scheme}" media="(prefers-color-scheme: ${scheme})" content="${color}" />`,
			);
		}
	});

	test("lists the any and maskable icons", () => {
		expect(
			manifest.icons.map((icon: ManifestIcon) => [icon.src, icon.purpose]),
		).toEqual([
			["/icon-192.png", "any"],
			["/icon-512.png", "any"],
			["/icon-maskable-512.png", "maskable"],
		]);
	});

	test.each(manifest.icons as ManifestIcon[])(
		"$src exists with the size it declares",
		({ src, sizes, type }) => {
			expect(type).toBe("image/png");
			const [square] = /^(\d+)x\1$/.exec(sizes) ?? [];
			const bytes = readFileSync(join(publicDir, src));
			expect(pngSize(bytes).join("x")).toBe(square);
		},
	);
});
