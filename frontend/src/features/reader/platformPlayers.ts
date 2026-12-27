// SPDX-License-Identifier: AGPL-3.0-only

/** The platforms' players (architecture §14), when Play videos and audio in
    the reader is on: a card's page address, as the extraction made it (§7.4),
    read by one pattern per platform into the player's address, rebuilt from
    the ids alone. Nothing of the page's address but those ids reaches the
    frame. It imports nothing, so that the renderer still loads on its own. */

export type Player = { url: string; kind: "video" | "audio" };

const ID = /^[\w-]+$/;
const DIGITS = /^\d+$/;

type Read = (url: URL, parent: string) => Player | null;

const video = (url: string): Player => ({ url, kind: "video" });
const audio = (url: string): Player => ({ url, kind: "audio" });

function youtube(url: URL): Player | null {
	const list = url.searchParams.get("list") ?? "";
	if (url.pathname === "/playlist" && ID.test(list))
		return video(
			`https://www.youtube-nocookie.com/embed/videoseries?list=${list}`,
		);
	const id = url.searchParams.get("v") ?? "";
	if (url.pathname !== "/watch" || !ID.test(id)) return null;
	const start = /^(\d+)s$/.exec(url.searchParams.get("t") ?? "")?.[1];
	return video(
		`https://www.youtube-nocookie.com/embed/${id}${start ? `?start=${start}` : ""}`,
	);
}

function vimeo(url: URL): Player | null {
	const match = /^\/(\d+)(?:\/([0-9a-f]+))?$/.exec(url.pathname);
	if (!match) return null;
	return video(
		`https://player.vimeo.com/video/${match[1]}${match[2] ? `?h=${match[2]}` : ""}`,
	);
}

function dailymotion(url: URL): Player | null {
	const id = /^\/video\/(\w+)$/.exec(url.pathname)?.[1];
	return id ? video(`https://www.dailymotion.com/embed/video/${id}`) : null;
}

function twitch(url: URL, parent: string): Player | null {
	const id = /^\/videos\/(\d+)$/.exec(url.pathname)?.[1];
	const channel = /^\/(\w+)$/.exec(url.pathname)?.[1];
	const which = id ? `video=v${id}` : channel ? `channel=${channel}` : null;
	if (!which) return null;
	// Twitch plays only inside the page it names.
	return video(
		`https://player.twitch.tv/?${which}&parent=${encodeURIComponent(parent)}`,
	);
}

function twitchClip(url: URL, parent: string): Player | null {
	const clip = /^\/([\w-]+)$/.exec(url.pathname)?.[1];
	if (!clip) return null;
	return video(
		`https://clips.twitch.tv/embed?clip=${clip}&parent=${encodeURIComponent(parent)}`,
	);
}

function streamable(url: URL): Player | null {
	const id = /^\/(\w+)$/.exec(url.pathname)?.[1];
	return id ? video(`https://streamable.com/e/${id}`) : null;
}

function spotify(url: URL): Player | null {
	const match = /^\/(episode|show|track|album|playlist)\/(\w+)$/.exec(
		url.pathname,
	);
	return match
		? audio(`https://open.spotify.com/embed/${match[1]}/${match[2]}`)
		: null;
}

function soundcloudPlayer(page: string): Player {
	return audio(
		`https://w.soundcloud.com/player/?url=${encodeURIComponent(page)}`,
	);
}

function soundcloud(url: URL): Player | null {
	return /^(\/[\w-]+){2,3}$/.test(url.pathname)
		? soundcloudPlayer(`https://soundcloud.com${url.pathname}`)
		: null;
}

function soundcloudApi(url: URL): Player | null {
	if (url.pathname !== "/player/") return null;
	const match =
		/^https:\/\/api\.soundcloud\.com\/(tracks|playlists)\/(\d+)$/.exec(
			url.searchParams.get("url") ?? "",
		);
	return match
		? soundcloudPlayer(`https://api.soundcloud.com/${match[1]}/${match[2]}`)
		: null;
}

function applePodcasts(url: URL): Player | null {
	if (!/^\/[a-z]{2}\/podcast\/(?:[\w%-]+\/)?id\d+$/.test(url.pathname))
		return null;
	const episode = url.searchParams.get("i") ?? "";
	return audio(
		`https://embed.podcasts.apple.com${url.pathname}${DIGITS.test(episode) ? `?i=${episode}` : ""}`,
	);
}

// PeerTube is left out: it can be any host, whose own page a crafted card
// would frame inside the reader.
const HOSTS = new Map<string, Read>(
	Object.entries({
		"www.youtube.com": youtube,
		"youtube.com": youtube,
		"vimeo.com": vimeo,
		"www.dailymotion.com": dailymotion,
		"www.twitch.tv": twitch,
		"clips.twitch.tv": twitchClip,
		"streamable.com": streamable,
		"open.spotify.com": spotify,
		"soundcloud.com": soundcloud,
		"w.soundcloud.com": soundcloudApi,
		"podcasts.apple.com": applePodcasts,
	}),
);

/** The player of the card linking `page`, played inside `parent` (the app's
    host name), or null when no pattern reads it. */
export function playerOf(page: URL, parent: string): Player | null {
	if (page.protocol !== "https:" || page.username || page.password) return null;
	return HOSTS.get(page.hostname)?.(page, parent) ?? null;
}
