// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import { renderMarkdown } from "./markdown";

const ARTICLE = "https://blog.example.com/posts/hello";
const LABELS = {
	copy: "Copy",
	video: (host: string) => `Video · ${host}`,
	audio: (host: string) => `Audio · ${host}`,
	audioFile: (host: string) => `Audio file · ${host}`,
	play: "Play",
	playOn: (card: string) => `Play ${card}`,
	openFile: "Open file",
	openVideo: "Open video",
	openAudio: "Open audio",
	page: (site: string) => `Article from ${site}`,
	image: "Open image",
	description: "Description",
	showMore: "Show more",
};

function render(markdown: string): string {
	return renderMarkdown(markdown, ARTICLE, LABELS).trim();
}

/** As the reader renders it, with the platforms' players. */
function reader(markdown: string): string {
	return renderMarkdown(markdown, ARTICLE, LABELS, {
		players: "feedora.example.com",
	}).trim();
}

/** `html` with each icon as `<svg/>`, its paths being Lucide's. */
function icons(html: string): string {
	return html.replace(
		/<svg [^>]*aria-hidden="true"[^>]*>.*?<\/svg>/g,
		"<svg/>",
	);
}

test("renders Markdown", () => {
	expect(render("Some *text* and `code`.")).toBe(
		"<p>Some <em>text</em> and <code>code</code>.</p>",
	);
});

test("shows raw HTML as text", () => {
	expect(render('<script>alert("x")</script>')).toBe(
		"&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;",
	);
	expect(render("Hi <img src=x onerror=alert(1)> there")).toBe(
		"<p>Hi &lt;img src=x onerror=alert(1)&gt; there</p>",
	);
	expect(render('[<b onclick="x">bold</b>](https://example.com)')).toContain(
		"&lt;b onclick=&quot;x&quot;&gt;bold&lt;/b&gt;</a>",
	);
});

test.each(["kbd", "code", "pre", "script"])(
	"shows raw HTML as text after a <%s>",
	(tag) => {
		// Browsers read a tag whose value holds an equals sign; marked doesn't.
		const html = render(
			`Press <${tag}><meta http-equiv=refresh content=0;url=https://example.com/?a=1> & <form action=a=1>`,
		);
		expect(html).toContain("&lt;meta http-equiv=refresh");
		expect(html).toContain("&amp; &lt;form action=a=1&gt;");
	},
);

test("links open the http(s) or mailto target in a new tab, without referrer", () => {
	expect(render('[Docs](https://example.com/a?b=1&c=2 "The docs")')).toBe(
		'<p><a href="https://example.com/a?b=1&amp;c=2" title="The docs" target="_blank" rel="noopener noreferrer">Docs</a></p>',
	);
	expect(render("[Mail](mailto:me@example.com)")).toBe(
		'<p><a href="mailto:me@example.com" target="_blank" rel="noopener noreferrer">Mail</a></p>',
	);
	expect(render("See https://example.com/x.")).toContain(
		'<a href="https://example.com/x" target="_blank" rel="noopener noreferrer">',
	);
});

test("relative targets resolve against the article's URL", () => {
	expect(render("[Next](../next)")).toContain(
		'href="https://blog.example.com/next"',
	);
	expect(render("![A chart](/img/chart.png)")).toContain(
		'src="https://blog.example.com/img/chart.png"',
	);
	expect(renderMarkdown("[Next](../next)", "not a url", LABELS).trim()).toBe(
		"<p>Next</p>",
	);
});

test.each([
	"javascript:alert(1)",
	"JavaScript:alert(1)",
	"java&#115;cript:alert(1)",
	"&#x6A;avascript:alert(1)",
	"data:text/html,<script>alert(1)</script>",
	"vbscript:msgbox(1)",
	"file:///etc/passwd",
	"blob:https://example.com/1",
])("a link to %s keeps only its text", (href) => {
	const html = render(`[Click](${href}) and <${href}>`);
	expect(html).not.toMatch(/<a\b/);
	expect(html).toContain("Click");
	expect(html).not.toMatch(/href="(?!https:\/\/blog\.example\.com\/)/);
});

test.each(["%20javascript:alert(1)", "javascript&colon;alert(1)"])(
	"%s is a path on the article's site",
	(href) => {
		expect(render(`[Click](${href})`)).toMatch(
			/^<p><a href="https:\/\/blog\.example\.com\/posts\/[^"]*alert\(1\)"/,
		);
	},
);

test("images are lazy, without referrer, and only from http(s)", () => {
	expect(render('![A cat](https://cdn.example.com/cat.jpg "Kitty")')).toBe(
		'<p><button type="button" data-image><img src="https://cdn.example.com/cat.jpg" alt="A cat" title="Kitty" loading="lazy" decoding="async" referrerpolicy="no-referrer"></button></p>',
	);
	expect(render("![A cat](javascript:alert(1))")).toBe("<p>A cat</p>");
	expect(render("![A cat](data:image/png;base64,AAAA)")).toBe("<p>A cat</p>");
	expect(render('![<b>"x"</b>](mailto:a@example.com)')).toBe(
		"<p>&lt;b&gt;&quot;x&quot;&lt;/b&gt;</p>",
	);
});

test("an image opens full size, unless it is a link", () => {
	// Without alt text, the button still has a name.
	expect(render("![](https://cdn.example.com/a.png)")).toBe(
		'<p><button type="button" data-image aria-label="Open image"><img src="https://cdn.example.com/a.png" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer"></button></p>',
	);
	expect(
		render(
			"[![A](https://cdn.example.com/a.png)](https://blog.example.com/a) ![B](https://cdn.example.com/b.png)",
		),
	).toBe(
		'<p><a href="https://blog.example.com/a" target="_blank" rel="noopener noreferrer"><img src="https://cdn.example.com/a.png" alt="A" loading="lazy" decoding="async" referrerpolicy="no-referrer"></a> <button type="button" data-image><img src="https://cdn.example.com/b.png" alt="B" loading="lazy" decoding="async" referrerpolicy="no-referrer"></button></p>',
	);
	// A link that is dropped leaves an image that opens.
	expect(
		render("[![A](https://cdn.example.com/a.png)](javascript:alert(1))"),
	).toContain("<button");
});

test("a link that shows no text has a name, or is left out", () => {
	const linked =
		"[![](https://cdn.example.com/map.png)](https://example.com/large)";
	expect(render(linked)).toContain(
		'<a href="https://example.com/large" target="_blank" rel="noopener noreferrer" aria-label="example.com"><img ',
	);
	expect(render(linked.replace("large", 'large "The map"'))).toContain(
		'title="The map"',
	);
	expect(render(linked.replace("[!", "[See !"))).not.toContain("aria-label");
	// An AI answer shows no image: nothing is left to follow.
	expect(
		renderMarkdown(linked, ARTICLE, LABELS, { hasImages: false }),
	).not.toContain("<a ");
	expect(render("[](https://example.com/large)")).not.toContain("<a ");
});

test("an image takes its declared size and is upgraded to https", () => {
	expect(
		render("![A](http://cdn.example.com/a.png?v=2#feedora-size=640x480)"),
	).toContain(
		'src="https://cdn.example.com/a.png?v=2" alt="A" width="640" height="480"',
	);
	// Any other fragment is the image's own.
	expect(render("![A](https://cdn.example.com/a.svg#icon)")).toContain(
		'src="https://cdn.example.com/a.svg#icon" alt="A" loading',
	);
});

test("an attribute can't be broken out of", () => {
	const html = render(
		'[x](https://example.com/"onmouseover="alert(1) "a\\"b") ![y"z](https://example.com/"x.png)',
	);
	expect(html).not.toMatch(/"\s*onmouseover=/);
	expect(html).not.toMatch(/alt="y"z"/);
	expect(html).toContain('title="a&quot;b"');
});

test("code blocks are escaped, unhighlighted, with a Copy button", () => {
	expect(render("```html\n<p>Hi & bye</p>\n```")).toBe(
		'<div data-code><pre><code>&lt;p&gt;Hi &amp; bye&lt;/p&gt;</code></pre><button type="button" data-copy>Copy</button></div>',
	);
	expect(render("    indented()")).toContain("<pre><code>indented()</code>");
});

test("a video link is a card naming its host", () => {
	expect(
		icons(
			reader("[▶ Video · peertube.example](https://peertube.example/w/abc)"),
		),
	).toBe(
		'<p><a href="https://peertube.example/w/abc" target="_blank" rel="noopener noreferrer" data-media-card data-unspoken><span data-media-row><span data-media-icon><svg/></span><span data-media-label>Video · <span data-media-host>peertube.example</span></span><span data-media-open aria-hidden="true"><svg/><span>Open video</span></span></span></a></p>',
	);
	// Outside the reader, as in an AI answer, a plain link.
	expect(
		render("[▶ Video · youtube.com](https://www.youtube.com/watch?v=abc)"),
	).toBe(
		'<p><a href="https://www.youtube.com/watch?v=abc" target="_blank" rel="noopener noreferrer">Video · youtube.com</a></p>',
	);
	expect(render("[▶ Video · evil](javascript:alert(1))")).toBe(
		"<p>▶ Video · evil</p>",
	);
});

test("character references in targets, titles and alt texts are resolved once", () => {
	expect(
		render('[x](https://example.com/?a=1&amp;b=2 "Tom &amp; Jerry")'),
	).toContain(
		'href="https://example.com/?a=1&amp;b=2" title="Tom &amp; Jerry"',
	);
	expect(
		render("![Tom &amp; *Jerry* &#60;3](https://example.com/a.png)"),
	).toContain('alt="Tom &amp; Jerry &lt;3"');
	expect(render("![x](https://example.com/a.png?&unknown;)")).toContain(
		'src="https://example.com/a.png?&amp;unknown;"',
	);
});

test("a size of zero is no size", () => {
	expect(
		render("![A](https://example.com/a.png#feedora-size=0x480)"),
	).toContain('alt="A" loading');
});

test("headings sit below the article's title", () => {
	expect(render("# One\n\n## *Two*\n\n##### Five")).toBe(
		"<h3>One</h3>\n<h4><em>Two</em></h4>\n<h6>Five</h6>",
	);
});

test("a table scrolls in its own box", () => {
	expect(render("| a | b |\n|---|---|\n| 1 | <i>2</i> |")).toMatch(
		/^<div data-table><table>[\s\S]*<td>&lt;i&gt;2&lt;\/i&gt;<\/td>[\s\S]*<\/table>\n<\/div>$/,
	);
});

test("without images, an image is its alt text and loads nothing", () => {
	const html = renderMarkdown(
		"See ![the chart](https://e.com/c.png?data=secret) here.",
		"https://e.com/a",
		LABELS,
		{ hasImages: false },
	);
	expect(html).toBe("<p>See the chart here.</p>\n");
});

test("a digest's links open only its own articles in the app", () => {
	const digest = (markdown: string) =>
		renderMarkdown(markdown, "", LABELS, {
			hasImages: false,
			items: new Set([7]),
		}).trim();
	expect(digest("[Le *Monde*](feedora:item/7)")).toBe(
		'<p><a href="/item/7" data-item="7">Le <em>Monde</em></a></p>',
	);
	for (const other of [
		"[x](feedora:item/9)",
		"[x](FEEDORA:item/7)",
		"[x](feedora&#58;item/7)",
		"[x](feedora:item/07)",
		"<feedora:item/9>",
	]) {
		expect(digest(other)).not.toContain("<a");
	}
	// Elsewhere, such a link is text.
	expect(render("[x](feedora:item/7)")).toBe("<p>x</p>");
});

test("an audio platform's card names its host and loads nothing", () => {
	expect(
		icons(reader("[▶ Audio · example.com](https://podcasts.example.com/e/1)")),
	).toBe(
		'<p><a href="https://podcasts.example.com/e/1" target="_blank" rel="noopener noreferrer" data-media-card data-unspoken><span data-media-row><span data-media-icon><svg/></span><span data-media-label>Audio · <span data-media-host>podcasts.example.com</span></span><span data-media-open aria-hidden="true"><svg/><span>Open audio</span></span></span></a></p>',
	);
});

test("an audio file of the text is a Play for the bar, over https", () => {
	expect(
		icons(render("[♪ Audio file](http://cdn.example.com/a%20b.mp3)")),
	).toBe(
		'<p><span data-media-card data-unspoken><span data-media-row><button type="button" data-play="https://cdn.example.com/a%20b.mp3" data-file="http://cdn.example.com/a%20b.mp3"><svg/>Play</button><span data-media-label>Audio file · <span data-media-host>cdn.example.com</span></span><a href="http://cdn.example.com/a%20b.mp3" target="_blank" rel="noopener noreferrer" data-media-open><svg/><span>Open file</span></a></span></span></p>',
	);
	// Relative to the article, as other links.
	expect(render("[♪ Audio file](/e.mp3)")).toContain(
		'data-play="https://blog.example.com/e.mp3"',
	);
});

test("the article's own audio file isn't shown again in its text", () => {
	const own = (markdown: string) =>
		renderMarkdown(markdown, "https://blog.example.com/post", LABELS, {
			players: "feedora.example.com",
			ownAudio: "http://cdn.example.com/a%20b.mp3",
		}).trim();
	expect(
		own("[♪ Audio file](https://cdn.example.com/a%20b.mp3)\n\nThe notes."),
	).toBe("<p>The notes.</p>");
	// Another file, and a link to the same one in a sentence, stay.
	expect(own("[♪ Audio file](https://cdn.example.com/c.mp3)")).toContain(
		"data-play",
	);
	expect(own("Get [the file](https://cdn.example.com/a%20b.mp3).")).toContain(
		"the file</a>",
	);
});

test("a video file of the text plays in place with its size and poster", () => {
	expect(
		render(
			"[▶ Video file](https://cdn.example.com/v.mp4#feedora-media&width=1280&height=720&poster=http%3A%2F%2Fcdn.example.com%2Fp.jpg)",
		),
	).toBe(
		'<p><span data-video-file><video src="https://cdn.example.com/v.mp4" controls playsinline preload="none" poster="https://cdn.example.com/p.jpg" width="1280" height="720"></video><a href="https://cdn.example.com/v.mp4" target="_blank" rel="noopener noreferrer" data-unspoken>Open file</a></span></p>',
	);
	expect(
		render("[▶ Video file](https://cdn.example.com/v.mp4#feedora-media)"),
	).toContain(
		'<video src="https://cdn.example.com/v.mp4" controls playsinline preload="none"></video>',
	);
});

test("a video marker gives only what it may", () => {
	const html = render(
		"[▶ Video file](https://cdn.example.com/v.mp4#feedora-media&width=0&height=9e9&poster=javascript%3Aalert(1)&autoplay=1)",
	);
	expect(html).toContain(
		'<video src="https://cdn.example.com/v.mp4" controls playsinline preload="none"></video>',
	);
	expect(html).not.toContain("autoplay");
	expect(html).not.toContain("javascript");
});

test("a media file link that isn't one stays a link or text", () => {
	// No marker: the extraction made no such video.
	expect(reader("[▶ Video file](https://cdn.example.com/v.mp4)")).toContain(
		"data-media-card",
	);
	expect(render("[♪ Audio file](javascript:alert(1))")).toBe(
		"<p>♪ Audio file</p>",
	);
	expect(render("[♪ Audio file](mailto:a@example.com)")).toBe(
		'<p><a href="mailto:a@example.com" target="_blank" rel="noopener noreferrer">♪ Audio file</a></p>',
	);
	// A quote in the address can't leave its attribute.
	expect(render('[♪ Audio file](https://e.com/a"b.mp3)')).toContain(
		'data-play="https://e.com/a%22b.mp3"',
	);
});

test("an AI answer's media file links stay links: no poster loads", () => {
	const answer = (markdown: string) =>
		renderMarkdown(markdown, "https://e.com/a", LABELS, { hasImages: false });
	const video = answer(
		"[▶ Video file](https://x.example.com/v.mp4#feedora-media&poster=https%3A%2F%2Fattacker.example.com%2F%3Fd%3Dsecret)",
	);
	expect(video).not.toContain("<video");
	expect(video).not.toContain(' poster="');
	const audio = answer("[♪ Audio file](https://x.example.com/a.mp3)");
	expect(audio).not.toContain("data-play");
	expect(audio).toContain('href="https://x.example.com/a.mp3"');
});

test("a poster's quotes and brackets stay inside its attribute", () => {
	const html = render(
		"[▶ Video file](https://cdn.example.com/v.mp4#feedora-media&poster=https%3A%2F%2Fcdn.example.com%2Fp.jpg%22%3E%3Cscript%3E)",
	);
	expect(html).not.toContain("<script");
	expect(html).toContain(
		'poster="https://cdn.example.com/p.jpg%22%3E%3Cscript%3E"',
	);
});

test("with the platforms' players on, a known card gets Play in its row", () => {
	const html = renderMarkdown(
		"[▶ Video · youtube.com](https://www.youtube.com/watch?v=abc)",
		ARTICLE,
		LABELS,
		{ players: "feedora.example.com" },
	).trim();
	expect(icons(html)).toBe(
		'<p><span data-media-card data-unspoken><span data-media-row><button type="button" data-player="https://www.youtube-nocookie.com/embed/abc" data-kind="video" data-title="Video · youtube.com" aria-label="Play Video · youtube.com"><svg/>Play</button><span data-media-label>Video · <span data-media-host>youtube.com</span></span><a href="https://www.youtube.com/watch?v=abc" target="_blank" rel="noopener noreferrer" data-media-open><svg/><span>Open video</span></a></span></span></p>',
	);
	// Off, or a card no pattern reads: the card alone.
	expect(
		render("[▶ Video · youtube.com](https://www.youtube.com/watch?v=abc)"),
	).not.toContain("data-player");
	expect(
		renderMarkdown(
			"[▶ Video · example.com](https://example.com/talk)",
			ARTICLE,
			LABELS,
			{ players: "feedora.example.com" },
		),
	).not.toContain("data-player");
});

test("a card on a host named like an object's own key stays a card", () => {
	for (const host of ["constructor", "__proto__", "toString"]) {
		expect(
			renderMarkdown(`[▶ Video · x](https://${host}/x)`, ARTICLE, LABELS, {
				players: "feedora.example.com",
			}),
		).not.toContain("data-player");
	}
});

test("a card's words around its host follow the language's order", () => {
	const html = renderMarkdown(
		"[▶ Video · youtube.com](https://www.youtube.com/watch?v=abc)",
		ARTICLE,
		{ ...LABELS, video: (host: string) => `${host} <動画>` },
		{ players: "feedora.example.com" },
	);
	expect(html).toContain(
		"<span data-media-label><span data-media-host>youtube.com</span> &lt;動画&gt;</span>",
	);
});

const timed = (at: string, seconds: number, words: string) =>
	`[${at}](https://www.youtube.com/watch?v=abc_123&t=${seconds}s) ${words}`;

const TRANSCRIPT_ONLY = [
	"## Transcript",
	"*English (auto-generated)*",
	timed("0:00", 0, "Hello."),
	timed("0:32", 32, "First."),
	timed("1:05", 65, "Second."),
	timed("1:48", 108, "Third."),
].join("\n\n");
const TRANSCRIPT = `The description.\n\n${TRANSCRIPT_ONLY}`;

test("a video's transcript is a card, its paragraphs after the third behind Show more", () => {
	const html = icons(reader(TRANSCRIPT));
	expect(html).toContain(
		"<p>The description.</p>\n<section data-text-card data-transcript><div data-text-head><svg/><h4>Transcript</h4>\n<span data-text-details><em>English (auto-generated)</em></span></div><div data-text-content><p>",
	);
	const shown = html.slice(0, html.indexOf("data-text-rest"));
	expect(shown).toContain("Second.");
	expect(shown).not.toContain("Third.");
	expect(html).toMatch(
		/<div data-text-rest hidden="until-found"><p><a [^>]*>1:48<\/a> Third\.<\/p>\n<\/div><button type="button" data-text-more>Show more<\/button><\/div><\/section>$/,
	);
});

test("a short transcript has no Show more, and one without a track name no name", () => {
	const html = reader(
		["## Transcript", timed("0:00", 0, "Hello.")].join("\n\n"),
	);
	expect(html).toContain("data-transcript");
	expect(html).not.toContain("data-text-more");
	expect(html).not.toContain("data-text-details");
});

test("a heading followed by anything else than timed paragraphs is no transcript", () => {
	for (const markdown of [
		["## Transcript", timed("0:00", 0, "Hello."), "A plain paragraph."],
		["## Transcript", "[0:00](https://example.com/watch?v=a&t=0s) Hello."],
		["## Notes", "*an aside*"],
	]) {
		expect(reader(markdown.join("\n\n"))).not.toContain("data-transcript");
	}
});

test("outside the reader, as in an AI answer, a transcript stays plain text", () => {
	expect(render(TRANSCRIPT)).not.toContain("data-transcript");
});

const VIDEO = "https://www.youtube.com/watch?v=abc_123";
const CARD = `[▶ Video · youtube.com](${VIDEO})`;

function video(markdown: string, url = VIDEO): string {
	return renderMarkdown(markdown, url, LABELS, {
		players: "feedora.example.com",
	}).trim();
}

const lines = (count: number) =>
	Array.from({ length: count }, (_, n) => `Line ${n + 1}.`).join("\n\n");

test("a video's description is a card after its video, whole when alone", () => {
	const html = icons(video(`${CARD}\n\n${lines(30)}`));
	expect(html).toContain(
		"</p>\n<section data-text-card data-description><div data-text-head><svg/><h4 data-added data-unspoken>Description</h4></div><div data-text-content><p>Line 1.</p>",
	);
	expect(html).toMatch(/<p>Line 30\.<\/p>\n<\/div><\/section>$/);
	expect(html).not.toContain("data-text-more");
});

test("a long description is folded when a transcript follows", () => {
	const html = video([CARD, lines(30), TRANSCRIPT_ONLY].join("\n\n"));
	const [description = "", transcript] = html.split("data-transcript");
	const [shown, rest] = description.split("data-text-rest");
	expect(shown).toContain("Line 6.");
	expect(shown).not.toContain("Line 7.");
	expect(rest).toContain("Line 7.");
	expect(rest).toContain("Line 30.");
	expect(transcript).toContain("Hello.");
	// Nothing worth folding.
	expect(
		video([CARD, lines(8), TRANSCRIPT_ONLY].join("\n\n")).split(
			"data-transcript",
		)[0],
	).not.toContain("data-text-rest");
	// A long paragraph counts for the lines it takes.
	expect(
		video(
			[CARD, "word ".repeat(120), lines(5), TRANSCRIPT_ONLY].join("\n\n"),
		).split("data-text-rest")[0],
	).not.toContain("Line 1.");
});

test("every address of a video's page names it", () => {
	for (const url of [
		"https://www.youtube.com/shorts/abc_123",
		"https://m.youtube.com/watch?v=abc_123&t=5s",
		"https://youtu.be/abc_123",
	]) {
		expect(video(`${CARD}\n\nWords.`, url)).toContain("data-description");
	}
});

test("a video without a description, or an article that starts with one, has no card", () => {
	expect(video(CARD)).not.toContain("data-text-card");
	expect(video([CARD, TRANSCRIPT_ONLY].join("\n\n"))).not.toContain(
		"data-description",
	);
	for (const url of [
		ARTICLE,
		"https://www.youtube.com/watch?v=other",
		"https://example.com/watch?v=abc_123",
		"",
	]) {
		expect(video(`${CARD}\n\nWords.`, url)).not.toContain("data-description");
	}
	expect(video(`${CARD} and words.\n\nMore.`)).not.toContain(
		"data-description",
	);
	// In an AI answer.
	expect(renderMarkdown(`${CARD}\n\nWords.`, VIDEO, LABELS)).not.toContain(
		"data-description",
	);
});

test("the link between a post's text and its page's is the page's label", () => {
	const url = "https://en.example.com/wiki/Foo_(bar)?a=1&b=2";
	const link =
		"[Article · en.example.com](https://en.example.com/wiki/Foo_%28bar%29?a=1&b=2)";
	const post = (markdown: string, players?: string) =>
		renderMarkdown(markdown, url, LABELS, { players });
	const both = post(`My post.\n\n${link}\n\nThe page.`, "feedora.example.com");
	expect(both).toMatch(
		/<p>My post\.<\/p>\s*<h3 data-text-label data-added data-unspoken><svg.*<span>Article from en\.example\.com<\/span><\/h3>\s*<p>The page\.<\/p>/,
	);
	// Its word translated.
	expect(
		post(link.replace("Article", "記事"), "feedora.example.com"),
	).toContain("data-text-label");
	// Other links to the page, links elsewhere, and an AI answer.
	for (const other of [
		`See ${link}`,
		link.replace("Article · ", ""),
		"[Article · example.com](https://example.com/)",
	]) {
		expect(post(other, "feedora.example.com")).not.toContain("data-text-label");
	}
	expect(post(link)).not.toContain("data-text-label");
});
