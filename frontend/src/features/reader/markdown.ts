// SPDX-License-Identifier: AGPL-3.0-only

// The article body as HTML: the archived Markdown through `marked`. These
// renderer settings are the security boundary for article text (the CSP is
// behind them): raw HTML is shown as text, links go only to http(s) and mailto
// targets, and images only to http(s) ones. The reader loads this module on
// demand, so `marked` stays out of the initial bundle.

// It imports only `marked` and the media URL check, so that it can load on
// its own.
import { Marked, Renderer, type Token, type Tokens } from "marked";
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
// The text of the link between a post's text and its page's: "Article · {site}".
const PAGE = /^\S.* · \S+$/;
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
const TRANSCRIPT_ICON = svg(
	'<path d="M15 18H3"/><path d="M17 6H3"/><path d="M21 12H3"/>',
);
const DESCRIPTION_ICON = svg(
	'<path d="M21 5H3"/><path d="M15 12H3"/><path d="M17 19H3"/>',
);
const PAGE_ICON = svg(
	'<circle cx="12" cy="12" r="10"/><path d="M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20"/><path d="M2 12h20"/>',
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
	/** The label of the page that follows a post's text, naming its site. */
	page: (site: string) => string;
	/** The name of a button that opens an image without alt text full size. */
	image: string;
	/** The name of a video's description. */
	description: string;
	/** The button that shows the rest of a description or a transcript. */
	showMore: string;
};

// A YouTube transcript's paragraph starts with a link to its moment
// (architecture §7.2): "[1:05](https://www.youtube.com/watch?v=ID&t=65s)".
const TIME_LINK = /^https:\/\/www\.youtube\.com\/watch\?v=[\w-]+&t=\d+s$/;
const TIME_TEXT = /^\d+(?::\d{2}){1,2}$/;

// The paragraphs a transcript shows before Show more.
const TRANSCRIPT_FIRST = 3;
// The lines a description shows before Show more, when a transcript follows.
const DESCRIPTION_FIRST = 6;

function isTimed(token: Token): token is Tokens.Paragraph {
	if (token.type !== "paragraph") return false;
	const [first] = (token as Tokens.Paragraph).tokens;
	return (
		first?.type === "link" &&
		TIME_LINK.test((first as Tokens.Link).href) &&
		TIME_TEXT.test((first as Tokens.Link).text)
	);
}

/** Where a video's transcript starts among the text's blocks, if it has one:
    a heading followed, but for an italic line (the track's name), by timed
    paragraphs to the text's end. Found by its shape, so texts stored before
    need nothing (architecture §7.2). */
function transcriptStart(tokens: Token[]): number | null {
	const blocks = tokens
		.map((token, index) => ({ token, index }))
		.filter(({ token }) => token.type !== "space");
	for (let at = blocks.length - 1; at >= 0; at--) {
		const block = blocks[at];
		if (block?.token.type !== "heading") continue;
		let rest = blocks.slice(at + 1).map(({ token }) => token);
		const [name] = rest;
		if (name?.type === "paragraph" && isItalic(name as Tokens.Paragraph)) {
			rest = rest.slice(1);
		}
		return rest.length > 0 && rest.every(isTimed) ? block.index : null;
	}
	return null;
}

function isItalic(paragraph: Tokens.Paragraph): boolean {
	return paragraph.tokens.length === 1 && paragraph.tokens[0]?.type === "em";
}

export type Options = {
	hasImages?: boolean;
	items?: ReadonlySet<number>;
	/** For the platforms' players (§14), the app's host name, which some
	    of them need; left out, as for AI answers, the cards stay links. */
	players?: string;
	/** The article's own audio file, whose card above the text plays it: the
	    text's card for the same file is left out (product §5, App cards). */
	ownAudio?: string;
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
	{ hasImages = true, items, players, ownAudio }: Options = {},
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

			// After a tag such as <kbd> or <code>, marked takes text for HTML
			// that is escaped already, a tag it can't parse included.
			text(token) {
				return Renderer.prototype.text.call(this, { ...token, escaped: false });
			},

			// The link between a post's text and its page's is the page's label
			// (architecture §7.4), which highlights and Listen skip.
			paragraph(token) {
				if (ownAudio && isOwnAudio(token, base, ownAudio)) return "";
				const site = players === undefined ? null : ownPage(token, articleUrl);
				return site === null
					? Renderer.prototype.paragraph.call(this, token)
					: `<h3 data-text-label data-added data-unspoken>${PAGE_ICON}<span>${escapeHtml(labels.page(site))}</span></h3>\n`;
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
				// Nothing to read: an image without alt text is named by where it
				// leads, and a link that shows nothing is left out.
				if (!text.trim() && !title) {
					if (!content.includes("<img ")) return content;
					const name = hostName(url) || url.pathname;
					return `<a ${attrs} aria-label="${escapeHtml(name)}">${content}</a>`;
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
	const tokens = marked.lexer(markdown);
	const render = (blocks: Token[]) => marked.parser(blocks);
	if (players === undefined) return render(tokens);
	const end = transcriptStart(tokens) ?? tokens.length;
	const start = ownVideo(tokens[0], base) ? 1 : end;
	return (
		render(tokens.slice(0, start)) +
		description(
			tokens
				.slice(start, end)
				.map(({ raw }) => raw)
				.join(""),
			end < tokens.length,
			(text) => marked.parser(marked.lexer(text)),
			labels,
		) +
		(end < tokens.length ? transcript(tokens.slice(end), render, labels) : "")
	);
}

/** The site of the article's page when a paragraph is the link that starts
    the page's text: to the article's own address, its text ending with the
    site, whatever the word before (a translation has its own). */
function ownPage(
	{ tokens }: Tokens.Paragraph,
	articleUrl: string,
): string | null {
	const [link, ...others] = tokens;
	if (link?.type !== "link" || others.length > 0) return null;
	const { href, text } = link as Tokens.Link;
	const url = safeUrl(href, articleUrl, IMAGE_PROTOCOLS);
	// The address as a link target has these characters escaped.
	const own = articleUrl.replace(
		/[()<>\\`]/g,
		(c) => `%${c.charCodeAt(0).toString(16).toUpperCase()}`,
	);
	if (!url || url.href !== safeUrl(own, own, IMAGE_PROTOCOLS)?.href)
		return null;
	return PAGE.test(text) && !VIDEO.test(text) && !AUDIO.test(text)
		? hostName(url)
		: null;
}

/** Whether a paragraph is only the card of the audio file at `ownAudio`. */
function isOwnAudio(
	{ tokens }: Tokens.Paragraph,
	base: string,
	ownAudio: string,
): boolean {
	const [link, ...others] = tokens;
	if (link?.type !== "link" || others.length > 0) return false;
	const { href, text } = link as Tokens.Link;
	const url = safeUrl(href, base, IMAGE_PROTOCOLS);
	return (
		text === AUDIO_FILE && !!url && httpsUrl(url.href) === httpsUrl(ownAudio)
	);
}

/** A YouTube video's id, from any address of its page. */
function videoId(url: URL): string | null {
	const host = hostName(url).replace(/^m\./, "");
	if (host !== "youtube.com" && host !== "youtu.be") return null;
	return (
		url.searchParams.get("v") ??
		/^\/(?:shorts\/|live\/)?([\w-]+)$/.exec(url.pathname)?.[1] ??
		null
	);
}

/** Whether a text's first block is the media card of the article's own video:
    what follows is then its description (architecture §7.2). A post that
    only starts with a video has another address. */
function ownVideo(block: Token | undefined, articleUrl: string): boolean {
	if (block?.type !== "paragraph" || !articleUrl) return false;
	const [link, ...others] = (block as Tokens.Paragraph).tokens;
	if (link?.type !== "link" || others.length > 0) return false;
	const { href, text } = link as Tokens.Link;
	const url = safeUrl(href, articleUrl, IMAGE_PROTOCOLS);
	const id = url && videoId(url);
	return VIDEO.test(text) && !!id && id === videoId(new URL(articleUrl));
}

/** Where a description is folded: after the line that makes DESCRIPTION_FIRST
    on the screen, or null when little would be left behind Show more. */
function foldAt(text: string): number | null {
	const lines = text.split("\n");
	// A link's address, which holds no bracket (architecture §7.4), doesn't
	// show; one that opens again ends the search, so that a line of many
	// brackets is read once.
	const sizes = lines.map((line) =>
		Math.ceil(line.replace(/\]\([^()]*\)/g, "").trim().length / 80),
	);
	if (sizes.reduce((sum, size) => sum + size, 0) <= DESCRIPTION_FIRST + 3)
		return null;
	let shown = 0;
	let count = 0;
	while (shown < DESCRIPTION_FIRST) shown += sizes[count++] ?? 1;
	return lines.slice(0, count).join("\n").length;
}

/** A video's description as a card (product §5, App cards), folded when the
    transcript follows. Its name is no part of the text, so neither highlights
    nor Listen read it. */
function description(
	text: string,
	hasTranscript: boolean,
	render: (text: string) => string,
	labels: Labels,
): string {
	if (!text.trim()) return "";
	const fold = (hasTranscript && foldAt(text)) || text.length;
	return textCard(
		"data-description",
		`${DESCRIPTION_ICON}<h4 data-added data-unspoken>${escapeHtml(labels.description)}</h4>`,
		render(text.slice(0, fold)),
		render(text.slice(fold)),
		labels,
	);
}

/** A card inside the text: its header row, its first part, and the rest, if
    any, behind Show more, which the browser's find in page also opens. */
function textCard(
	kind: string,
	head: string,
	shown: string,
	rest: string,
	labels: Labels,
): string {
	return `<section data-text-card ${kind}><div data-text-head>${head}</div><div data-text-content>${shown}${
		rest
			? `<div data-text-rest hidden="until-found">${rest}</div><button type="button" data-text-more>${escapeHtml(labels.showMore)}</button>`
			: ""
	}</div></section>\n`;
}

/** A video's transcript as a card (product §5, App cards): its heading and
    the track's name, then its first paragraphs and the others behind Show
    more. Its text is the text's own, so highlights and Listen find it as
    before. */
function transcript(
	tokens: Token[],
	render: (blocks: Token[]) => string,
	labels: Labels,
): string {
	const [heading, ...after] = tokens.filter((token) => token.type !== "space");
	let paragraphs = after;
	let name = "";
	const [first] = after;
	if (first && !isTimed(first)) {
		name = render([first]).replace(/^<p>|<\/p>\s*$/g, "");
		paragraphs = after.slice(1);
	}
	return textCard(
		"data-transcript",
		`${TRANSCRIPT_ICON}${render(heading ? [heading] : [])}${
			name ? `<span data-text-details>${name}</span>` : ""
		}`,
		render(paragraphs.slice(0, TRANSCRIPT_FIRST)),
		render(paragraphs.slice(TRANSCRIPT_FIRST)),
		labels,
	);
}
