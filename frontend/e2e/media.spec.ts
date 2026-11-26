import { expect, type Page, test } from "@playwright/test";
import type { Item, ItemMedia, ItemRow } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { serveMp3 } from "./mp3";
import { DEFAULT_SETTINGS, serveStatus } from "./status";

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
		media,
		lang: "en",
		expected_seconds: 5,
		read: false,
		starred: false,
		feedback: null,
		summary: null,
		has_discussion: false,
		discussion_summary: null,
		story: [],
		topics: [],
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
		read: false,
		starred: false,
		label: null,
		story_others: 0,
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
		article(page).getByRole("link", { name: /Audio · open\.spotify\.com/ }),
	).toHaveAttribute("href", "https://open.spotify.com/episode/abc");
	await expect(
		article(page).getByRole("link", { name: "Open file" }),
	).toHaveCount(2);
	await expectAccessibleInBothSchemes(page, { screenshot: "media-text" });

	// From the keyboard, as with a click.
	await article(page).getByRole("button", { name: "Play" }).press("Enter");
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

test("with platform players on, Play shows the platform's player above its card", async ({
	page,
}) => {
	await serve(page, [
		{
			...item(1, null),
			text: "[▶ Video · youtube.com](https://www.youtube.com/watch?v=abc)",
		},
	]);
	await page.route("/api/settings", (route) =>
		route.fulfill({ json: { ...DEFAULT_SETTINGS, reader_embeds: true } }),
	);
	// The page as the server sends it with the setting on (test_web.py).
	await page.route("/item/1", async (route) => {
		const response = await route.fetch();
		const headers = response.headers();
		const policy = `${headers["content-security-policy"]}; frame-src https:`;
		await route.fulfill({
			response,
			headers: { ...headers, "content-security-policy": policy },
		});
	});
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

	await play.click();
	const frame = article(page).locator("iframe");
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
	// The card stays, the link to the platform.
	await expect(
		article(page).getByRole("link", { name: /Video · youtube\.com/ }),
	).toHaveAttribute("href", "https://www.youtube.com/watch?v=abc");
	await expect(play).toHaveCount(0);
});

test("platform players stay off by default: the card alone", async ({
	page,
}) => {
	await serve(page, [
		{
			...item(1, null),
			text: "[▶ Video · youtube.com](https://www.youtube.com/watch?v=abc)",
		},
	]);
	await page.goto("/item/1");
	await expect(
		article(page).getByRole("link", { name: /Video · youtube\.com/ }),
	).toBeVisible();
	await expect(
		article(page).getByRole("button", { name: /^Play/ }),
	).toHaveCount(0);
});

test("platform players turned on wait for the next load", async ({ page }) => {
	await serve(page, [
		{
			...item(1, null),
			text: "[▶ Video · youtube.com](https://www.youtube.com/watch?v=abc)",
		},
	]);
	let settings = DEFAULT_SETTINGS;
	await page.route("/api/settings", async (route) => {
		if (route.request().method() === "PATCH")
			settings = { ...settings, ...route.request().postDataJSON() };
		await route.fulfill({ json: settings });
	});
	await page.goto("/settings#reading");
	const players = page.getByRole("switch", {
		name: "Play videos and audio in the reader",
	});
	await players.press("Space");
	await expect(players).toBeChecked();

	// The page's policy still refuses frames: no Play until the next load.
	await page.evaluate(() => {
		history.pushState({ inApp: true }, "", "/item/1");
		dispatchEvent(new PopStateEvent("popstate"));
	});
	await expect(
		article(page).getByRole("link", { name: /Video · youtube\.com/ }),
	).toBeVisible();
	await expect(
		article(page).getByRole("button", { name: /^Play/ }),
	).toHaveCount(0);
});
