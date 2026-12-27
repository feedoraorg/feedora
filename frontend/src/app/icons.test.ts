// SPDX-License-Identifier: AGPL-3.0-only

/// <reference types="node" />
// Checks the icon files in public/, the web app manifest and the links to them
// in index.html.
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { inflateSync } from "node:zlib";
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

// The pixels of an 8-bit, non-interlaced RGB or RGBA PNG, as rows of bytes.
function pngRows(bytes: Buffer): { channels: number; rows: Buffer[] } {
	const [width, height] = pngSize(bytes);
	expect([bytes.readUInt8(24), bytes.readUInt8(28)]).toEqual([8, 0]);
	const colorType = bytes.readUInt8(25);
	expect([2, 6]).toContain(colorType);
	const channels = colorType === 6 ? 4 : 3;
	const chunks: Buffer[] = [];
	for (let at = 8; at < bytes.length; ) {
		const length = bytes.readUInt32BE(at);
		if (bytes.subarray(at + 4, at + 8).toString("latin1") === "IDAT")
			chunks.push(bytes.subarray(at + 8, at + 8 + length));
		at += length + 12;
	}
	const data = inflateSync(Buffer.concat(chunks));
	const stride = width * channels;
	const rows: Buffer[] = [];
	let above = Buffer.alloc(stride);
	for (let y = 0; y < height; y++) {
		const start = y * (stride + 1);
		const filter = data.readUInt8(start);
		const row = Buffer.from(data.subarray(start + 1, start + 1 + stride));
		for (let x = 0; x < stride; x++) {
			const a = x >= channels ? row.readUInt8(x - channels) : 0;
			const b = above.readUInt8(x);
			const c = x >= channels ? above.readUInt8(x - channels) : 0;
			row.writeUInt8((row.readUInt8(x) + predict(filter, a, b, c)) & 0xff, x);
		}
		rows.push(row);
		above = row;
	}
	return { channels, rows };
}

// The value a PNG filter predicts from the bytes left, above and above-left.
function predict(filter: number, a: number, b: number, c: number): number {
	if (filter === 0) return 0;
	if (filter === 1) return a;
	if (filter === 2) return b;
	if (filter === 3) return (a + b) >> 1;
	const p = a + b - c;
	const [pa, pb, pc] = [Math.abs(p - a), Math.abs(p - b), Math.abs(p - c)];
	if (pa <= pb && pa <= pc) return a;
	return pb <= pc ? b : c;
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

	// Launchers cut the maskable icon to a circle, a squircle or a rounded
	// square, centered on the tile, so the mark must look centered in all of
	// them and stay inside the 80% safe zone. Across, it is symmetric. Down,
	// centering its outline or its weight alone looks off when the two differ,
	// so the tile's center is halfway between them, on both axes.
	test("the maskable icon's mark looks centered, inside the safe zone", () => {
		const { channels, rows } = pngRows(
			readFileSync(join(publicDir, "icon-maskable-512.png")),
		);
		const size = rows.length;
		const center = size / 2;
		let ink = 0;
		let sumX = 0;
		let sumY = 0;
		let left = size;
		let right = 0;
		let top = size;
		let bottom = 0;
		let farthest = 0;
		rows.forEach((row, y) => {
			for (let x = 0; x < size; x++) {
				// The mark is white and the tile orange, so blue measures the mark.
				const weight = row.readUInt8(x * channels + 2) / 255;
				if (weight < 0.5) continue;
				ink += weight;
				sumX += weight * (x + 0.5);
				sumY += weight * (y + 0.5);
				left = Math.min(left, x);
				right = Math.max(right, x + 1);
				top = Math.min(top, y);
				bottom = Math.max(bottom, y + 1);
				farthest = Math.max(
					farthest,
					Math.hypot(x + 0.5 - center, y + 0.5 - center),
				);
			}
		});
		const across = (sumX / ink + (left + right) / 2) / 2;
		const down = (sumY / ink + (top + bottom) / 2) / 2;
		expect(Math.abs(across - center) / size).toBeLessThan(0.005);
		expect(Math.abs(down - center) / size).toBeLessThan(0.005);
		expect(farthest / size).toBeLessThan(0.39);
	});

	// A mark that mirrors onto itself looks centered under any mask.
	test("the maskable icon's mark is symmetric left to right", () => {
		const { channels, rows } = pngRows(
			readFileSync(join(publicDir, "icon-maskable-512.png")),
		);
		const size = rows.length;
		let differing = 0;
		for (const row of rows)
			for (let x = 0; x < size / 2; x++) {
				const left = row.readUInt8(x * channels + 2);
				const right = row.readUInt8((size - 1 - x) * channels + 2);
				if (Math.abs(left - right) > 64) differing++;
			}
		expect(differing / (size * size)).toBeLessThan(0.001);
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

	// background_color only paints Android's launch screen, matching the
	// dark theme; the page's theme-color meta tags follow the theme.
	test("launches on the dark background", () => {
		expect(manifest.background_color).toBe(darkBg);
	});

	// Chrome paints an installed app's navigation bar with the manifest's
	// theme_color, fixed at install time. Without one it uses its own
	// day/night colors, so the bar follows Android's light or dark theme.
	test("leaves the navigation bar to Android's theme", () => {
		expect(manifest).not.toHaveProperty("theme_color");
	});

	// Android's navigation bar then shows the page's background, whatever
	// the theme; Shell.module.css keeps the panes clear of the bars.
	// And Android lays the page out above its keyboard, instead of leaving
	// the keyboard over a field at the bottom.
	test("index.html draws the page behind the system bars and above the keyboard", () => {
		expect(indexHtml).toContain(
			'<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover, interactive-widget=resizes-content" />',
		);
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
