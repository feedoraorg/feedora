// SPDX-License-Identifier: AGPL-3.0-only

/// <reference types="node" />
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test } from "vitest";
import { playerOf } from "./platformPlayers";

const player = (page: string) => playerOf(new URL(page), "feedora.example.com");

const VIDEOS = [
	[
		"https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=90s",
		"https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ?start=90",
	],
	[
		"https://www.youtube.com/playlist?list=PLx0sYbCqOb8",
		"https://www.youtube-nocookie.com/embed/videoseries?list=PLx0sYbCqOb8",
	],
	[
		"https://vimeo.com/76979871/8f2a91c3d0",
		"https://player.vimeo.com/video/76979871?h=8f2a91c3d0",
	],
	[
		"https://www.dailymotion.com/video/x8abc12",
		"https://www.dailymotion.com/embed/video/x8abc12",
	],
	[
		"https://www.twitch.tv/videos/1234567",
		"https://player.twitch.tv/?video=v1234567&parent=feedora.example.com",
	],
	[
		"https://www.twitch.tv/somestreamer",
		"https://player.twitch.tv/?channel=somestreamer&parent=feedora.example.com",
	],
	[
		"https://clips.twitch.tv/FunnyClip-abc_12",
		"https://clips.twitch.tv/embed?clip=FunnyClip-abc_12&parent=feedora.example.com",
	],
	["https://streamable.com/ab12cd", "https://streamable.com/e/ab12cd"],
];

const AUDIOS = [
	[
		"https://open.spotify.com/episode/4rOoJ6Egrf8K2IrywzwOMk",
		"https://open.spotify.com/embed/episode/4rOoJ6Egrf8K2IrywzwOMk",
	],
	[
		"https://soundcloud.com/artist/a-track",
		"https://w.soundcloud.com/player/?url=https%3A%2F%2Fsoundcloud.com%2Fartist%2Fa-track",
	],
	[
		"https://w.soundcloud.com/player/?url=https%3A%2F%2Fapi.soundcloud.com%2Ftracks%2F293",
		"https://w.soundcloud.com/player/?url=https%3A%2F%2Fapi.soundcloud.com%2Ftracks%2F293",
	],
	[
		"https://podcasts.apple.com/us/podcast/the-daily/id1200361736?i=1000612345678",
		"https://embed.podcasts.apple.com/us/podcast/the-daily/id1200361736?i=1000612345678",
	],
];

test.each(VIDEOS)(
	"a video card's page plays in its platform's player: %s",
	(page, url) => {
		expect(player(page)).toEqual({ url, kind: "video" });
	},
);

test.each(AUDIOS)(
	"an audio card's page plays in its platform's player: %s",
	(page, url) => {
		expect(player(page)).toEqual({ url, kind: "audio" });
	},
);

test.each([
	// Only the ids go through: nothing else of the address reaches the frame.
	"https://www.youtube.com/watch?v=abc%22onload",
	"https://www.youtube.com/watch?v=abc/../../x",
	"https://www.youtube.com/embed/abc",
	"http://www.youtube.com/watch?v=abc",
	"https://user:pw@www.youtube.com/watch?v=abc",
	"https://vimeo.com/channels/staff",
	"https://www.twitch.tv/videos/12/x",
	"https://open.spotify.com/artist/0OdUWJ0sBjDrqHygGUXeCF",
	"https://soundcloud.com/artist",
	"https://w.soundcloud.com/player/?url=https%3A%2F%2Fevil.example.com%2Ftracks%2F1",
	"https://podcasts.apple.com/us/album/x/id1",
	// PeerTube can be any host: its card stays a link.
	"https://framatube.org/videos/watch/9c9de5e8-0a1e-484a-b099-e80766180a6d",
	// Names an object has of its own are no platform.
	"https://constructor/x",
	"https://__proto__/x",
	"https://tostring/x",
	"https://blog.example.com/post",
])("no player for a page no pattern reads: %s", (page) => {
	expect(player(page)).toBeNull();
});

test("Twitch's parent is the app's host, encoded", () => {
	expect(
		playerOf(new URL("https://www.twitch.tv/videos/1"), "a&b.example.com")?.url,
	).toBe("https://player.twitch.tv/?video=v1&parent=a%26b.example.com");
});

// The page's CSP allows frames from these hosts alone (backend/feedora/app.py).
test("the CSP allows frames from exactly the players' hosts", () => {
	const appPy = join(
		import.meta.dirname,
		"..",
		"..",
		"..",
		"..",
		"backend",
		"feedora",
		"app.py",
	);
	const hosts = /PLAYER_HOSTS = \(([^)]*)\)/.exec(
		readFileSync(appPy, "utf8"),
	)?.[1];
	const allowed = [...(hosts ?? "").matchAll(/"([^"]+)"/g)].map(
		([, host]) => host,
	);
	const players = [...VIDEOS, ...AUDIOS].map(
		([, url = ""]) => new URL(url).origin,
	);
	expect(allowed.sort()).toEqual([...new Set(players)].sort());
});
