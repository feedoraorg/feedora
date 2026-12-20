import { expect, test } from "vitest";
import { answerKey as demoKey } from "../src/demo/answers";
import { answerKey, localPath, parseEvents, rewrite } from "./demo-record";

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
