// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import type { Item, ItemMedia, ItemRow } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { serveMp3 } from "./mp3";
import { serveStatus } from "./status";

// An article's own audio or video file (architecture §14).

const AUDIO = "https://cdn.example.com/episode-212.mp3";
const VIDEO = "https://cdn.example.com/demo.mp4";

function item(id: number, media: ItemMedia | null): Item {
	return {
		id,
		title: `Episode ${id}: Rust drivers in the kernel`,
		url: `https://podcast.example.com/${id}`,
		author: null,
		published_at: "2026-11-24T06:00:00Z",
		first_seen_at: "2026-11-24T06:10:00Z",
		listed_at: "2026-11-24T06:00:00Z",
		sources: [
			{
				id: 1,
				title: "The Kernel Hour",
				comments_url: null,
				comments_site: null,
			},
		],
		text: "What this episode covers.",
		content_from: "feed",
		text_removed: false,
		page_blocked: null,
		has_feed_text: true,
		own_text: false,
		media,
		lang: "en",
		expected_seconds: 5,
		read: false,
		starred: false,
		picked: false,
		feedback: null,
		summary: null,
		has_discussion: false,
		discussion_summary: null,
		translations: [],
		story: [],
		topics: [],
		highlights: [],
	};
}

function row({ id, title, url }: Item): ItemRow {
	return {
		id,
		title,
		url,
		sources: [{ id: 1, title: "The Kernel Hour" }],
		published_at: null,
		first_seen_at: new Date().toISOString(),
		listed_at: new Date().toISOString(),
		read: false,
		starred: false,
		picked: false,
		label: null,
		story_others: 0,
		picture: null,
	};
}

/** Serves `items`, and records the requests for the media files. */
async function serve(page: Page, items: Item[]) {
	await serveStatus(page, { time_zone: "Europe/Paris" }, [], {
		items: items.map(row),
		next_cursor: null,
		newest: "newest-1",
	});
	await page.route(/\/api\/items\/\d+(\/state)?$/, (route) => {
		if (route.request().method() === "PUT")
			return route.fulfill({
				json: { read: true, starred: false, feedback: null },
			});
		const id = Number(/\/items\/(\d+)/.exec(route.request().url())?.[1]);
		return route.fulfill({ json: items.find((found) => found.id === id) });
	});
	const asked: string[] = [];
	await page.route("https://cdn.example.com/**", (route) => {
		asked.push(route.request().url());
		return route.request().url() === AUDIO
			? serveMp3(route)
			: route.fulfill({ status: 404 });
	});
	return asked;
}

const article = (page: Page) =>
	page.getByRole("region", { name: "Article", exact: true });

test("an episode's audio plays in the bar, from where it was left", async ({
	page,
}) => {
	const asked = await serve(page, [
		item(1, { url: AUDIO, type: "audio/mpeg", seconds: 3492 }),
	]);
	await page.goto("/item/1");
	// Under the header, as before the extras row.
	const card = article(page).getByRole("region", { name: "Audio file" });
	await expect(card).toContainText("58:12 · MP3 · cdn.example.com");
	await expect(card.getByRole("link", { name: "Open file" })).toHaveAttribute(
		"href",
		AUDIO,
	);
	await expectAccessibleInBothSchemes(page, { screenshot: "media-audio" });
	// Nothing is asked of the file's host before Play.
	expect(asked).toEqual([]);

	await card.getByRole("button", { name: "Play" }).click();
	const player = page.getByRole("region", { name: "Player" });
	await expect(player.getByRole("button", { name: "Pause" })).toBeVisible();
	await expect(player.getByRole("link").first()).toHaveText(
		"Episode 1: Rust drivers in the kernel",
	);
	const seek = player.getByRole("slider", { name: "Position" });
	await expect(seek).toHaveAttribute("aria-valuetext", /of 0:40$/);
	await player.getByRole("button", { name: "Forward 15 seconds" }).click();
	await expect
		.poll(async () => Number(await seek.inputValue()))
		.toBeGreaterThanOrEqual(15);
	await player.getByRole("button", { name: "Pause" }).click();

	// Closed and played again, it goes on from there.
	await player.getByRole("button", { name: "Close the player" }).click();
	await card.getByRole("button", { name: "Play" }).click();
	await expect
		.poll(async () => Number(await seek.inputValue()))
		.toBeGreaterThanOrEqual(15);
});

test("an episode that can't be had offers its file", async ({ page }) => {
	const missing = "https://cdn.example.com/missing.mp3";
	await serve(page, [
		item(1, { url: missing, type: "audio/mpeg", seconds: null }),
	]);
	await page.goto("/item/1");
	const card = article(page).getByRole("region", { name: "Audio file" });
	await expect(card).toContainText("MP3 · cdn.example.com");
	await card.getByRole("button", { name: "Play" }).click();

	const player = page.getByRole("region", { name: "Player" });
	await expect(player.getByRole("alert")).toHaveText("Couldn't play it.");
	await expect(player.getByRole("link", { name: "Open file" })).toHaveAttribute(
		"href",
		missing,
	);
});

test("an article's video plays in place, loading nothing before Play", async ({
	page,
}) => {
	const asked = await serve(page, [
		item(1, {
			url: "http://cdn.example.com/demo.mp4",
			type: "video/mp4",
			seconds: null,
		}),
	]);
	await page.goto("/item/1");
	const video = article(page).locator("video");
	// Over https, as images are.
	await expect(video).toHaveAttribute("src", VIDEO);
	await expect(video).toHaveAttribute("preload", "none");
	await expect(video).toHaveAttribute("controls");
	await expect(video).toHaveJSProperty("autoplay", false);
	// Its link is the address as published: no media-src holds a link.
	await expect(
		article(page).getByRole("link", { name: "Open file" }),
	).toHaveAttribute("href", "http://cdn.example.com/demo.mp4");
	const box = await video.boundingBox();
	expect(box && Math.round((box.width / box.height) * 9)).toBe(16);
	expect(asked).toEqual([]);
});

test("a video and the bar pause each other, however either starts", async ({
	page,
}) => {
	await page.addInitScript(() => {
		const counted = window as { videoPauses?: number };
		const pause = HTMLVideoElement.prototype.pause;
		counted.videoPauses = 0;
		HTMLVideoElement.prototype.pause = function (this: HTMLVideoElement) {
			counted.videoPauses = (counted.videoPauses ?? 0) + 1;
			return pause.call(this);
		};
	});
	await serve(page, [
		item(1, { url: AUDIO, type: "audio/mpeg", seconds: null }),
		item(2, { url: VIDEO, type: "video/mp4", seconds: null }),
	]);
	const pauses = () =>
		page.evaluate(() => (window as { videoPauses?: number }).videoPauses);
	await page.goto("/item/1");
	await article(page).getByRole("button", { name: "Play" }).click();
	const player = page.getByRole("region", { name: "Player" });
	await expect(player.getByRole("button", { name: "Pause" })).toBeVisible();

	// The bar plays on into the next article, whose video then starts.
	await page.evaluate(() => {
		history.pushState({ inApp: true }, "", "/item/2");
		dispatchEvent(new PopStateEvent("popstate"));
	});
	await expect(article(page).locator("video")).toBeAttached();
	await expect(player.getByRole("button", { name: "Pause" })).toBeVisible();
	// The file can't really play here: its start is what matters.
	await article(page)
		.locator("video")
		.evaluate((video) => video.dispatchEvent(new Event("play")));
	await expect(
		player.getByRole("button", { name: "Play", exact: true }),
	).toBeVisible();

	// The bar's own Play, not the article's, pauses the video again.
	const before = await pauses();
	await player.getByRole("button", { name: "Play", exact: true }).click();
	await expect(player.getByRole("button", { name: "Pause" })).toBeVisible();
	await expect.poll(pauses).toBeGreaterThan(before ?? 0);
});

test("an episode whose address is its file has nothing to re-fetch", async ({
	page,
}) => {
	await serve(page, [
		{
			...item(1, { url: AUDIO, type: "audio/mpeg", seconds: null }),
			url: AUDIO,
		},
	]);
	await page.goto("/item/1");
	await article(page).getByRole("button", { name: "More actions" }).click();
	await expect(page.getByRole("menu")).toBeVisible();
	await expect(
		page.getByRole("menuitem", { name: "Re-fetch article" }),
	).toHaveCount(0);
});

test("audio and video in an article's text play like its own file", async ({
	page,
}) => {
	await serve(page, [
		{
			...item(1, null),
			text: [
				"Listen first:",
				`[♪ Audio file](${AUDIO})`,
				"Then the demo:",
				`[▶ Video file](${VIDEO}#feedora-media&width=640&height=360&poster=https%3A%2F%2Fcdn.example.com%2Fp.jpg)`,
				"[▶ Audio · spotify.com](https://open.spotify.com/episode/abc)",
			].join("\n\n"),
		},
	]);
	await page.goto("/item/1");
	const video = article(page).locator("video");
	await expect(video).toHaveAttribute("preload", "none");
	await expect(video).toHaveAttribute(
		"poster",
		"https://cdn.example.com/p.jpg",
	);
	const box = await video.boundingBox();
	expect(box && Math.round((box.width / box.height) * 9)).toBe(16);
	await expect(
		article(page).getByRole("link", { name: "Open audio" }),
	).toHaveAttribute("href", "https://open.spotify.com/episode/abc");
	await expect(
		article(page).getByRole("link", { name: "Open file" }),
	).toHaveCount(2);
	await expectAccessibleInBothSchemes(page, { screenshot: "media-text" });

	// From the keyboard, as with a click.
	await article(page)
		.getByRole("button", { name: "Play", exact: true })
		.press("Enter");
	const player = page.getByRole("region", { name: "Player" });
	await expect(player.getByRole("button", { name: "Pause" })).toBeVisible();
	await expect(player.getByRole("link").first()).toHaveText(
		"Episode 1: Rust drivers in the kernel",
	);
	// The text's video starting pauses the bar.
	await video.evaluate((element) => element.dispatchEvent(new Event("play")));
	await expect(
		player.getByRole("button", { name: "Play", exact: true }),
	).toBeVisible();
});

test("Play shows the platform's player in its card, framing nothing before", async ({
	page,
}) => {
	await serve(page, [
		{
			...item(1, null),
			text: "[▶ Video · youtube.com](https://www.youtube.com/watch?v=abc)",
		},
	]);
	const framed: string[] = [];
	await page.route("https://www.youtube-nocookie.com/**", (route) => {
		framed.push(route.request().url());
		return route.fulfill({ contentType: "text/html", body: "<p>Player</p>" });
	});
	await page.goto("/item/1");
	const play = article(page).getByRole("button", {
		name: "Play Video · youtube.com",
	});
	await expect(play).toBeVisible();
	await expectAccessibleInBothSchemes(page, { screenshot: "platform-card" });
	// Nothing is framed before the press.
	expect(framed).toEqual([]);

	// One card: Play, the kind and host, then Open.
	const card = article(page).locator("[data-media-card]");
	await expect(card).toHaveCount(1);
	await expect(card).toContainText("Video · youtube.com");
	await expect(card.getByRole("link", { name: "Open video" })).toHaveAttribute(
		"href",
		"https://www.youtube.com/watch?v=abc",
	);
	// Play has the app's button size, not the article's text size.
	await expect(play).toHaveCSS("font-size", "13px");

	await play.click();
	const frame = card.locator("iframe");
	await expect(frame).toHaveAttribute(
		"src",
		"https://www.youtube-nocookie.com/embed/abc",
	);
	await expect(frame).toHaveAttribute(
		"sandbox",
		"allow-scripts allow-same-origin allow-presentation allow-popups",
	);
	await expect(frame).toHaveAttribute("referrerpolicy", "strict-origin");
	await expect(frame).toHaveAttribute("title", "Video · youtube.com");
	// The button pressed is gone: the focus is on the player.
	await expect(frame).toBeFocused();
	await expect.poll(() => framed).toHaveLength(1);
	// The player opens at the top of the card, its row under it.
	expect(
		await card.evaluate((element) => element.firstElementChild?.tagName),
	).toBe("IFRAME");
	await expect(card).toContainText("Video · youtube.com");
	await expect(card.getByRole("link", { name: "Open video" })).toHaveAttribute(
		"href",
		"https://www.youtube.com/watch?v=abc",
	);
	await expect(play).toHaveCount(0);
});

test("a video's transcript is a card that shows its first paragraphs, then the rest", async ({
	page,
}) => {
	const timed = (at: string, seconds: number, text: string) =>
		`[${at}](https://www.youtube.com/watch?v=demo&t=${seconds}s) ${text}`;
	await serve(page, [
		{
			...item(1, null),
			text: [
				"What this episode covers.",
				"## Transcript",
				"*English (auto-generated)*",
				timed("0:00", 0, "First."),
				timed("0:32", 32, "Second."),
				timed("1:05", 65, "Third."),
				timed("1:48", 108, "Fourth."),
			].join("\n\n"),
		},
	]);
	await page.goto("/item/1");
	const body = article(page);
	await expect(body.getByRole("heading", { name: "Transcript" })).toBeVisible();
	await expect(body.getByText("English (auto-generated)")).toBeVisible();
	await expect(body.getByText("Third.")).toBeVisible();
	await expect(body.getByText("Fourth.")).toBeHidden();
	await expectAccessibleInBothSchemes(page);

	await body.getByRole("button", { name: "Show more" }).click();
	await expect(body.getByText("Fourth.")).toBeVisible();
	await expect(body.getByRole("link", { name: "1:48" })).toBeFocused();
	await expect(body.getByRole("button", { name: "Show more" })).toHaveCount(0);
});

test("a video's description is a card, folded over its transcript", async ({
	page,
}) => {
	const url = "https://www.youtube.com/watch?v=demo";
	await serve(page, [
		{
			...item(1, null),
			url,
			text: [
				`[▶ Video · youtube.com](${url})`,
				"How the first drivers written in Rust reached the kernel, and what the maintainers learned on the way.",
				"The slides: [https://example.com/slides](https://example.com/slides)",
				"Chapters",
				...[
					"Intro",
					"The first driver",
					"Review",
					"What broke",
					"Bindings",
				].map((name, n) => `${n * 4}:00 ${name}`),
				"Music: [https://example.com/music](https://example.com/music)",
				"Thanks for watching.",
				"## Transcript",
				"*English (auto-generated)*",
				`[0:00](${url}&t=0s) Welcome back to the show.`,
				`[0:32](${url}&t=32s) Today we look at drivers.`,
			].join("\n\n"),
		},
	]);
	await page.goto("/item/1");
	const body = article(page);
	await expect(
		body.getByRole("heading", { name: "Description" }),
	).toBeVisible();
	await expect(body.getByText("The slides:")).toBeVisible();
	await expect(body.getByText("Thanks for watching.")).toBeHidden();
	await expect(body.getByText("Welcome back to the show.")).toBeVisible();
	await expectAccessibleInBothSchemes(page);

	await body.getByRole("button", { name: "Show more" }).click();
	await expect(body.getByText("Thanks for watching.")).toBeVisible();
	await expect(body.getByRole("button", { name: "Show more" })).toHaveCount(0);
});
