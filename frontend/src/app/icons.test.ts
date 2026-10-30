/// <reference types="node" />
// Checks the icon files in public/ and the links to them in index.html.
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, test } from "vitest";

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
