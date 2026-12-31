// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import { HOST as DEMO_HOST, answerKey as demoKey } from "../src/demo/answers";
import { SECTIONS } from "../src/features/settings/sections";
import {
	answerKey,
	HOST,
	listOf,
	localPath,
	mediaAddresses,
	ownPictures,
	PAGES,
	parseEvents,
	picturePath,
	rewrite,
} from "./demo-record";

test("the recorder keys answers as the demo finds them", () => {
	for (const path of [
		"/api/items?view=stream&unread=false&order=top",
		"/api/status",
		"/api/search?q=v%C3%A9lo",
	]) {
		const url = new URL(path, "https://feedora.example.com");
		expect(answerKey("get", url)).toBe(demoKey("GET", url));
	}
});

test("every section of Settings is recorded", () => {
	expect(PAGES.filter((path) => path.startsWith("/settings"))).toEqual(
		SECTIONS.map((section) => `/settings#${section}`),
	);
});

test("a stream's events are kept as the demo replays them", () => {
	expect(
		parseEvents(
			'event: delta\ndata: {"text": "Hi"}\n\n: keep-alive\n\nevent: done\r\ndata: {"cost": null}\r\n\r\n',
		),
	).toEqual([
		{ event: "delta", data: { text: "Hi" } },
		{ event: "done", data: { cost: null } },
	]);
});

test("files from other sites move to the demo, in every answer that names them", () => {
	const photo = new URL("https://northwind.example/photos/fab.jpg?w=800");
	expect(localPath(photo)).toBe("/demo/files/northwind.example/photos/fab.jpg");
	const moved = new Map([
		[photo.href, localPath(photo)],
		["https://velo.example/ep1.mp3", "/demo/files/velo.example/ep1.mp3"],
	]);
	const answers = JSON.stringify({
		text: `![Fab](${photo.href})`,
		media: { url: "https://velo.example/ep1.mp3" },
		link: "https://velo.example/ep1",
	});
	expect(JSON.parse(rewrite(answers, moved))).toEqual({
		text: "![Fab](/demo/files/northwind.example/photos/fab.jpg)",
		media: { url: "/demo/files/velo.example/ep1.mp3" },
		link: "https://velo.example/ep1",
	});
});

test("files are named by the demo's own address, which the demo puts back", () => {
	expect(HOST).toBe(DEMO_HOST);
});

test("a picture Feedora serves keeps an extension for its type", () => {
	const url = new URL(
		"https://feedora.example.com/api/items/77/picture?v=20261220",
	);
	expect(picturePath(url, "image/jpeg")).toBe(
		"/demo/files/api/items/77/picture.jpg",
	);
	expect(picturePath(url, "image/webp; q=1")).toBe(
		"/demo/files/api/items/77/picture.webp",
	);
	expect(picturePath(url, "application/octet-stream")).toBe(
		"/demo/files/api/items/77/picture",
	);
});

test("media named in the answers are found, not pages or Feedora's own files", () => {
	const text = JSON.stringify({
		text: "![Fab](https://northwind.example/photos/fab.jpg?w=800) and [the page](https://northwind.example/fab)",
		media: { url: "https://velo.example/audio/ep1.mp3", type: "audio/mpeg" },
		video:
			'<video src="https://gazette.example/media/festival.mp4" preload="none">',
		own: "https://feedora.example.com/api/items/1/picture.png",
	});
	expect(mediaAddresses(text, "https://feedora.example.com")).toEqual([
		"https://northwind.example/photos/fab.jpg?w=800",
		"https://velo.example/audio/ep1.mp3",
		"https://gazette.example/media/festival.mp4",
	]);
});

test("every picture of Feedora's own the rows and answers name is found once", () => {
	const text = JSON.stringify({
		answers: {
			"GET /api/sources": {
				json: [{ icon: "/api/sources/2/icon?v=20261220080000" }],
			},
			"GET /api/items/5": { json: { url: "/api/items/5", picture: null } },
		},
		rows: {
			7: { read: true, picture: "/api/items/7/picture?v=20261220" },
			77: { read: false, picture: "/api/items/77/picture?v=20261220" },
		},
		again: "/api/items/7/picture?v=20261220",
	});
	expect(ownPictures(text)).toEqual([
		"/api/sources/2/icon?v=20261220080000",
		"/api/items/7/picture?v=20261220",
		"/api/items/77/picture?v=20261220",
	]);
});

test("a video link keeps its size and poster, and its poster is moved too", () => {
	const poster = "https://gazette.example/media/festival.jpg";
	const link = `https://gazette.example/media/festival.mp4#feedora-media&width=640&height=360&poster=${encodeURIComponent(poster)}`;
	const text = JSON.stringify({ text: `[▶ Video file](${link})` });
	expect(mediaAddresses(text, "https://feedora.example.com")).toEqual([
		"https://gazette.example/media/festival.mp4",
		poster,
	]);
	const moved = new Map([
		["https://gazette.example/media/festival.mp4", "/demo/files/v.mp4"],
		[poster, "/demo/files/p.jpg"],
	]);
	expect(JSON.parse(rewrite(text, moved)).text).toBe(
		`[▶ Video file](/demo/files/v.mp4#feedora-media&width=640&height=360&poster=${encodeURIComponent("/demo/files/p.jpg")})`,
	);
});

test("a row keeps its story whichever list names it last", () => {
	const rows = {};
	const row = { id: 1, title: "Storm" };
	const grouped = listOf([{ ...row, story_others: 2 }], "newest", rows);
	const alone = listOf([{ ...row, story_others: 0 }], null, rows);
	expect([grouped.others, alone.others]).toEqual([{ 1: 2 }, {}]);
	expect(rows).toEqual({ 1: { ...row, story_others: 2 } });
});
