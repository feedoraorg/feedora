// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import { articleMarkdown } from "./copyMarkdown";

const ARTICLE = {
	title: "A new release",
	url: "https://blog.example.com/release",
	author: "Ada",
	listed_at: "2026-11-08T23:30:00Z",
	sources: [
		{ id: 1, title: "Example blog", comments_url: null, comments_site: null },
	],
	text: "Intro.\n\n![Chart](https://cdn.example.com/c.png#feedora-size=640x480)\n\nEnd.",
};

test("the title, a line with source, date and author, then the text", () => {
	expect(articleMarkdown(ARTICLE, "UTC")).toBe(
		"# A new release\n\n" +
			"[Example blog](https://blog.example.com/release) · 2026-11-08 · Ada\n\n" +
			"Intro.\n\n![Chart](https://cdn.example.com/c.png)\n\nEnd.\n",
	);
});

test("the date is the article's, in the app's time zone", () => {
	expect(articleMarkdown(ARTICLE, "Asia/Tokyo")).toContain(" · 2026-11-09 · ");
});

test("missing parts are left out", () => {
	expect(
		articleMarkdown(
			{ ...ARTICLE, author: null, sources: [], text: null },
			"UTC",
		),
	).toBe(
		"# A new release\n\n[blog.example.com](https://blog.example.com/release) · 2026-11-08\n",
	);
	expect(articleMarkdown({ ...ARTICLE, author: " ", text: "  " }, "UTC")).toBe(
		"# A new release\n\n[Example blog](https://blog.example.com/release) · 2026-11-08\n",
	);
});

test("the size marker goes from images with a title or in a link", () => {
	const markdown = articleMarkdown(
		{
			...ARTICLE,
			text: '![A](https://e.com/a.png#feedora-size=10x20 "Title") [![B](https://e.com/b.png#feedora-size=1x2)](https://e.com)',
		},
		"UTC",
	);
	expect(markdown).not.toContain("feedora-size");
	expect(markdown).toContain('![A](https://e.com/a.png "Title")');
	expect(markdown).toContain("[![B](https://e.com/b.png)](https://e.com)");
});

test("a video file's marker goes too, its link stays", () => {
	const markdown = articleMarkdown(
		{
			...ARTICLE,
			text: "[▶ Video file](https://e.com/v.mp4#feedora-media&width=1280&height=720&poster=https%3A%2F%2Fe.com%2Fp.jpg) and [▶ Video file](https://e.com/w.mp4#feedora-media)",
		},
		"UTC",
	);
	expect(markdown).not.toContain("feedora-media");
	expect(markdown).toContain(
		"[▶ Video file](https://e.com/v.mp4) and [▶ Video file](https://e.com/w.mp4)",
	);
});

test("a title or source can't break the heading or the link", () => {
	const markdown = articleMarkdown(
		{
			...ARTICLE,
			title: "Line one\nline two",
			url: "https://e.com/a (b)",
			sources: [
				{
					id: 1,
					title: "Blog [beta]",
					comments_url: null,
					comments_site: null,
				},
			],
		},
		"UTC",
	);
	expect(markdown).toMatch(/^# Line one line two\n/);
	expect(markdown).toContain("[Blog \\[beta\\]](https://e.com/a%20%28b%29)");
});

test("a stored summary comes first, under Article summary", () => {
	const markdown = articleMarkdown(
		{
			...ARTICLE,
			summary: { tldr: "Short.\nStill short.", points: ["One", "Two"] },
		},
		"UTC",
	);
	expect(markdown).toBe(
		"# A new release\n\n" +
			"[Example blog](https://blog.example.com/release) · 2026-11-08 · Ada\n\n" +
			"## Article summary\n\nShort.\nStill short.\n\n- One\n- Two\n\n" +
			"Intro.\n\n![Chart](https://cdn.example.com/c.png)\n\nEnd.\n",
	);
	expect(
		articleMarkdown(
			{ ...ARTICLE, summary: { tldr: "Only this.", points: [] } },
			"UTC",
		),
	).toContain("## Article summary\n\nOnly this.\n\nIntro.");
});

test("a stored discussion summary follows the summary, under Discussion summary", () => {
	const markdown = articleMarkdown(
		{
			...ARTICLE,
			summary: { tldr: "Short.", points: [] },
			discussion_summary: {
				text: "- Most agree.\n- Some don't.\n\n**Corrections and context:**\n- A fix.\n",
			},
		},
		"UTC",
	);
	expect(markdown).toContain(
		"## Article summary\n\nShort.\n\n## Discussion summary\n\n" +
			"- Most agree.\n- Some don't.\n\n**Corrections and context:**\n- A fix.\n\n" +
			"Intro.",
	);
	expect(
		articleMarkdown(
			{ ...ARTICLE, discussion_summary: { text: "- Alone." } },
			"UTC",
		),
	).toContain("· Ada\n\n## Discussion summary\n\n- Alone.\n\nIntro.");
});

test("a summary is copied as the Markdown the card renders", () => {
	const markdown = articleMarkdown(
		{
			...ARTICLE,
			summary: {
				tldr: "The *new* driver [ships](https://e.example/a).",
				points: ["**Faster**", "Nested:\n  - one"],
			},
		},
		"UTC",
	);
	expect(markdown).toContain(
		"## Article summary\n\nThe *new* driver [ships](https://e.example/a).\n\n" +
			"- **Faster**\n- Nested:\n  - one\n\n",
	);
});

test("highlights come last, in reading order, each a quote with its note", () => {
	const markdown = articleMarkdown(
		{
			...ARTICLE,
			text: "Intro.",
			highlights: [
				{ quote: "second\nline", note: null, start: 40 },
				{ quote: "first", note: "Worth a look.", start: 3 },
			],
		},
		"UTC",
	);
	expect(markdown).toMatch(
		/Intro\.\n\n## Highlights\n\n> first\n\nWorth a look\.\n\n> second line\n$/,
	);
});

test("an article without highlights has no Highlights heading", () => {
	expect(articleMarkdown({ ...ARTICLE, highlights: [] }, "UTC")).not.toContain(
		"## Highlights",
	);
});

test("a note keeps its lines and is never read as Markdown", () => {
	const markdown = articleMarkdown(
		{
			...ARTICLE,
			highlights: [
				{
					quote: "q",
					note: "> not a quote\n# nor a heading\n1. nor a list",
					start: 0,
				},
			],
		},
		"UTC",
	);
	expect(markdown).toContain(
		"> q\n\n\\> not a quote  \n\\# nor a heading  \n1\\. nor a list\n",
	);
});

test("a Hacker News story has the date it was posted, not its arrival's", () => {
	const hacker_news = {
		author: "ada",
		posted_at: "2026-11-07T08:00:00Z",
		text: "page",
		link: null,
	} as const;
	expect(articleMarkdown({ ...ARTICLE, hacker_news }, "UTC")).toContain(
		" · 2026-11-07 · ",
	);
});
