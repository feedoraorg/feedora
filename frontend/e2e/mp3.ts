// SPDX-License-Identifier: AGPL-3.0-only

import type { Route } from "@playwright/test";

/** `seconds` of silence as MPEG-1 Layer III frames, 32 kbit/s at 32 kHz
    mono: 144 bytes and 36 ms each, all zero after the header. */
function silence(seconds: number): Buffer {
	const frames = Math.ceil(seconds / 0.036);
	const audio = Buffer.alloc(frames * 144);
	for (let at = 0; at < audio.length; at += 144)
		audio.set([0xff, 0xfb, 0x18, 0xc0], at);
	return audio;
}

const MP3 = silence(40);

/** The MP3 with HTTP Range, as the server answers, so that seeking works. */
export function serveMp3(route: Route) {
	const range = /bytes=(\d+)-(\d*)/.exec(route.request().headers().range ?? "");
	if (!range) {
		return route.fulfill({
			contentType: "audio/mpeg",
			headers: { "accept-ranges": "bytes" },
			body: MP3,
		});
	}
	const start = Number(range[1]);
	const end = range[2] ? Number(range[2]) : MP3.length - 1;
	return route.fulfill({
		status: 206,
		contentType: "audio/mpeg",
		headers: {
			"accept-ranges": "bytes",
			"content-range": `bytes ${start}-${end}/${MP3.length}`,
		},
		body: MP3.subarray(start, end + 1),
	});
}
