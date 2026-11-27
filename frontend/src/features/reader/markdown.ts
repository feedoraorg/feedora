// The article body as HTML: the archived Markdown through `marked`. These
// renderer settings are the security boundary for article text (the CSP is
// behind them): raw HTML is shown as text, links go only to http(s) and mailto
// targets, and images only to http(s) ones. The reader loads this module on
// demand, so `marked` stays out of the initial bundle.

// It imports only `marked` and the media URL check, so that it can load on
// its own.
import { Marked, Renderer } from "marked";
import { httpsUrl } from "./mediaUrl";
import { playerOf } from "./platformPlayers";

const LINK_PROTOCOLS = new Set(["http:", "https:", "mailto:"]);
const IMAGE_PROTOCOLS = new Set(["http:", "https:"]);
// The extraction keeps an image's declared size on its URL (`#feedora-size=WxH`).
const SIZE = /^#feedora-size=([1-9]\d{0,4})x([1-9]\d{0,4})$/;
// A digest's link to one of its articles (architecture §12).
const APP_LINK = /^feedora:item\/([1-9]\d{0,18})$/;
// The texts the extraction gives the links that replace an embedded video or
// audio player, and an `<audio>` or `<video>` element (architecture §7.4).
const VIDEO = /^▶ Video\b/;
const AUDIO = /^▶ Audio\b/;
const VIDEO_FILE = "▶ Video file";
const AUDIO_FILE = "♪ Audio file";
// A video file's size and poster, on its URL: `#feedora-media&width=…`.
const MEDIA = /^#feedora-media(?:&|$)/;
const MEDIA_SIZE = /^[1-9]\d{0,4}$/;

const ESCAPES: Record<string, string> = {
	"&": "&amp;",
	"<": "&lt;",
	">": "&gt;",
	'"': "&quot;",
	"'": "&#39;",
};

const NAMED: Record<string, string> = {
	amp: "&",
	lt: "<",
	gt: ">",
	quot: '"',
	apos: "'",
	nbsp: "\u00a0",
};

/** `text` with its character references resolved, which marked leaves in link
    and image targets, titles and alt texts (extracted pages have `&amp;` in
    URLs). Unknown named references stay as they are. */
function decodeEntities(text: string): string {
	return text.replace(
		/&(?:#(\d{1,7})|#x([\da-f]{1,6})|([a-z]+));/gi,
		(reference, decimal?: string, hex?: string, name?: string) => {
			if (name) return NAMED[name.toLowerCase()] ?? reference;
			const code = decimal ? Number(decimal) : Number.parseInt(hex ?? "", 16);
			return code > 0 && code <= 0x10ffff && (code < 0xd800 || code > 0xdfff)
				? String.fromCodePoint(code)
				: "\ufffd";
		},
	);
}

function escapeHtml(text: string): string {
	return text.replace(/[&<>"']/g, (c) => ESCAPES[c] ?? c);
}

/** `href` as an absolute URL, resolved against the article's own URL, if its
    protocol is one of `protocols`. */
function safeUrl(
	href: string,
	base: string,
	protocols: Set<string>,
): URL | null {
	let url: URL;
	try {
		url = new URL(decodeEntities(href), base);
	} catch {
		return null;
	}
	return protocols.has(url.protocol) ? url : null;
}

function hostName(url: URL): string {
	return url.hostname.replace(/^www\./, "");
}

/** The element an `<audio>` or `<video>` element's file link becomes
    (architecture §14), or null for a link that is no such file's. Nothing
    loads before Play; the attributes are Feedora's own. */
function mediaFile(text: string, url: URL, labels: Labels): string | null {
	if (text !== VIDEO_FILE && text !== AUDIO_FILE) return null;
	const marker = url.hash;
	const file = new URL(url.href);
	file.hash = "";
	const src = httpsUrl(file.href);
	if (!src) return null;
	// Listen reads neither the link nor the host beside Play.
	const open = `<a href="${escapeHtml(file.href)}" target="_blank" rel="noopener noreferrer" data-unspoken>${escapeHtml(labels.openFile)}</a>`;
	if (text === AUDIO_FILE)
		// The reader's listener plays it in the player bar.
		return `<span data-audio-file><button type="button" data-play="${escapeHtml(
			src,
		)}" data-file="${escapeHtml(file.href)}"><span aria-hidden="true">▶</span> ${escapeHtml(
			labels.play,
		)}</button> <span data-unspoken>${escapeHtml(labels.audioFile(hostName(file)))}</span> ${open}</span>`;
	if (!MEDIA.test(marker)) return null;
	const params = new URLSearchParams(
		marker.slice(1).replace(/^feedora-media&?/, ""),
	);
	const width = params.get("width") ?? "";
	const height = params.get("height") ?? "";
	const size =
		MEDIA_SIZE.test(width) && MEDIA_SIZE.test(height)
			? ` width="${width}" height="${height}"`
			: "";
	const poster = httpsUrl(params.get("poster") ?? "");
	return `<span data-video-file><video src="${escapeHtml(src)}" controls playsinline preload="none"${
		poster ? ` poster="${escapeHtml(poster)}"` : ""
	}${size}></video>${open}</span>`;
}

/** The UI strings the HTML contains. */
export type Labels = {
	copy: string;
	/** A video link card's text, naming the video's site. */
	video: (host: string) => string;
	/** An audio link card's text, naming its site. */
	audio: (host: string) => string;
	/** An audio file's text beside its Play, naming its host. */
	audioFile: (host: string) => string;
	play: string;
	/** Play's name on a platform's card, naming the card. */
	playOn: (card: string) => string;
	/** The link to a media file, for one the browser can't play. */
	openFile: string;
	/** The name of a button that opens an image without alt text full size. */
	image: string;
};

/** Renders the Markdown of the article at `articleUrl`, which relative link
    and image targets are resolved against. Without `hasImages`, as for AI
    answers, images show as their alt text: an answer that a hostile
    article steered can't load a tracking image. A digest's links to its own
    `items` open them in the app; any other `feedora:` link is text. */
export function renderMarkdown(
	markdown: string,
	articleUrl: string,
	labels: Labels,
	{
		hasImages = true,
		items,
		players,
	}: {
		hasImages?: boolean;
		items?: ReadonlySet<number>;
		/** For the platforms' players (§14), the app's host name, which some
		    of them need; left out, as for AI answers, the cards stay links. */
		players?: string;
	} = {},
): string {
	let base = "";
	try {
		base = new URL(articleUrl).href;
	} catch {
		// Relative targets are then dropped.
	}
	// An image inside a link follows the link rather than opening full size.
	let inLink = false;
	const marked = new Marked({
		async: false,
		gfm: true,
		renderer: {
			// Raw HTML, a block or an inline tag, is shown as the text it is.
			html({ text }) {
				return escapeHtml(text);
			},

			link({ href, title, tokens }) {
				const item = Number(href.match(APP_LINK)?.[1]);
				if (items?.has(item)) {
					const content = this.parser.parseInline(tokens);
					return `<a href="/item/${item}" data-item="${item}">${content}</a>`;
				}
				const url = safeUrl(href, base, LINK_PROTOCOLS);
				inLink = url !== null;
				const content = this.parser.parseInline(tokens);
				inLink = false;
				if (!url) return content;
				const attrs = `href="${escapeHtml(url.href)}"${
					title ? ` title="${escapeHtml(decodeEntities(title))}"` : ""
				} target="_blank" rel="noopener noreferrer"`;
				const text = this.parser.parseInline(tokens, this.parser.textRenderer);
				// Not in an AI answer: a poster would load at once, as an image
				// would, and nothing there plays.
				const media =
					url.protocol === "mailto:" || !hasImages
						? null
						: mediaFile(text, url, labels);
				if (media) return media;
				const card = AUDIO.test(text)
					? labels.audio(hostName(url))
					: VIDEO.test(text)
						? labels.video(hostName(url))
						: null;
				if (card !== null && url.protocol !== "mailto:") {
					// Nothing loads from the platform until the card is clicked.
					const link = `<a ${attrs} data-video><span aria-hidden="true">▶</span> ${escapeHtml(
						card,
					)}</a>`;
					const player = players !== undefined ? playerOf(url, players) : null;
					if (!player) return link;
					// Play puts the player above the card (the reader's
					// listener), which stays as the link to the platform.
					return `<span data-player-card><button type="button" data-player="${escapeHtml(
						player.url,
					)}" data-kind="${player.kind}" data-title="${escapeHtml(card)}" aria-label="${escapeHtml(
						labels.playOn(card),
					)}"><span aria-hidden="true">▶</span> ${escapeHtml(labels.play)}</button>${link}</span>`;
				}
				return `<a ${attrs}>${content}</a>`;
			},

			image({ href, title, tokens }) {
				// The alt text is plain text, without Markdown marks or references.
				const alt = decodeEntities(
					this.parser.parseInline(tokens, this.parser.textRenderer),
				);
				const url = hasImages ? safeUrl(href, base, IMAGE_PROTOCOLS) : null;
				if (!url) return escapeHtml(alt);
				// The CSP allows only https images; browsers upgrade them anyway.
				url.protocol = "https:";
				const size = SIZE.exec(url.hash);
				if (size) url.hash = "";
				const image = `<img src="${escapeHtml(url.href)}" alt="${escapeHtml(alt)}"${
					title ? ` title="${escapeHtml(decodeEntities(title))}"` : ""
				}${
					size ? ` width="${size[1]}" height="${size[2]}"` : ""
				} loading="lazy" decoding="async" referrerpolicy="no-referrer">`;
				if (inLink) return image;
				// A button that the reader handles with one listener; the alt
				// text names it.
				return `<button type="button" data-image${
					alt.trim() ? "" : ` aria-label="${escapeHtml(labels.image)}"`
				}>${image}</button>`;
			},

			// Below the article's title (h2) under the page's (h1).
			heading({ tokens, depth }) {
				const level = Math.min(depth + 2, 6);
				return `<h${level}>${this.parser.parseInline(tokens)}</h${level}>\n`;
			},

			// Wide tables scroll inside their own box.
			table(token) {
				return `<div data-table>${Renderer.prototype.table.call(this, token)}</div>\n`;
			},

			// Plain monospace, no highlighting, with a Copy button that the
			// reader handles with one listener.
			code({ text }) {
				return `<div data-code><pre><code>${escapeHtml(text)}</code></pre><button type="button" data-copy>${escapeHtml(labels.copy)}</button></div>`;
			},
		},
	});
	return marked.parse(markdown) as string;
}
