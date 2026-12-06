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

// Lucide's play, external-link, video and audio-lines (ui/icons), written
// here as the renderer imports no component.
const svg = (paths: string) =>
	`<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">${paths}</svg>`;
const PLAY_ICON = svg(
	'<path d="M5 5a2 2 0 0 1 3.008-1.728l11.997 6.998a2 2 0 0 1 .003 3.458l-12 7A2 2 0 0 1 5 19z"/>',
);
const OPEN_ICON = svg(
	'<path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
);
const VIDEO_ICON = svg(
	'<path d="m16 13 5.223 3.482a.5.5 0 0 0 .777-.416V7.87a.5.5 0 0 0-.752-.432L16 10.5"/><rect x="2" y="6" width="14" height="12" rx="2"/>',
);
const AUDIO_ICON = svg(
	'<path d="M2 10v3"/><path d="M6 6v11"/><path d="M10 3v18"/><path d="M14 8v7"/><path d="M18 5v13"/><path d="M22 10v3"/>',
);

/** A media card's kind and host, as `label` words it ("Video · {host}"),
    the host set apart so that it can be muted. */
function mediaLabel(label: (host: string) => string, host: string): string {
	const [before = "", after = ""] = label("\u0000").split("\u0000");
	return `<span data-media-label>${escapeHtml(before)}<span data-media-host>${escapeHtml(
		host,
	)}</span>${escapeHtml(after)}</span>`;
}

/** A media card's Open, its words hidden in a narrow card. */
function openLink(href: string, label: string): string {
	return `<a href="${escapeHtml(href)}" target="_blank" rel="noopener noreferrer" data-media-open>${OPEN_ICON}<span>${escapeHtml(label)}</span></a>`;
}

/** A media card (architecture §14): one row of `lead` (Play, or the kind's
    icon), the kind and host, then `open`. Listen skips it. */
function mediaCard(
	lead: string,
	label: (host: string) => string,
	host: string,
	open: string,
): string {
	return `<span data-media-card data-unspoken><span data-media-row>${lead}${mediaLabel(
		label,
		host,
	)}${open}</span></span>`;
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
	if (text === AUDIO_FILE)
		// The reader's listener plays it in the player bar.
		return mediaCard(
			`<button type="button" data-play="${escapeHtml(src)}" data-file="${escapeHtml(
				file.href,
			)}">${PLAY_ICON}${escapeHtml(labels.play)}</button>`,
			labels.audioFile,
			hostName(file),
			openLink(file.href, labels.openFile),
		);
	// Listen doesn't read the link under the video.
	const open = `<a href="${escapeHtml(file.href)}" target="_blank" rel="noopener noreferrer" data-unspoken>${escapeHtml(labels.openFile)}</a>`;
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
	/** A platform card's link to the video or audio on its site. */
	openVideo: string;
	openAudio: string;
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
				const audio = AUDIO.test(text);
				if ((audio || VIDEO.test(text)) && url.protocol !== "mailto:") {
					const host = hostName(url);
					const label = audio ? labels.audio : labels.video;
					const openLabel = audio ? labels.openAudio : labels.openVideo;
					// Outside the reader, as in an AI answer, a plain link.
					if (players === undefined)
						return `<a ${attrs}>${escapeHtml(label(host))}</a>`;
					const player = playerOf(url, players);
					// Nothing loads from the platform until the card is clicked.
					if (!player)
						// One link, named by its kind and host alone.
						return `<a ${attrs} data-media-card data-unspoken><span data-media-row><span data-media-icon>${
							audio ? AUDIO_ICON : VIDEO_ICON
						}</span>${mediaLabel(label, host)}<span data-media-open aria-hidden="true">${OPEN_ICON}<span>${escapeHtml(
							openLabel,
						)}</span></span></span></a>`;
					// Play puts the player at the top of the card (the reader's
					// listener), its row staying under it.
					const card = label(host);
					return mediaCard(
						`<button type="button" data-player="${escapeHtml(
							player.url,
						)}" data-kind="${player.kind}" data-title="${escapeHtml(card)}" aria-label="${escapeHtml(
							labels.playOn(card),
						)}">${PLAY_ICON}${escapeHtml(labels.play)}</button>`,
						label,
						host,
						openLink(url.href, openLabel),
					);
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
