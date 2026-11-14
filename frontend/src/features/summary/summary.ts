import type { ArticleSummary, Settings } from "../../lib/apiTypes";
import { plural } from "../../lib/i18n";
import { formatUsd } from "../ai/usage";
import type { SummarySize } from "./useSummarize";

/** A summary as written: the TL;DR is what comes before the first "- "
    line, the key points the lines from there. Another shape is kept whole
    as the TL;DR. As the server splits it (architecture §11.5), so that the
    card streams in the shape it keeps. A stream's last point just started,
    a lone "-", is left out until its text comes. */
export function splitSummary(
	text: string,
	{ isPartial = false } = {},
): Pick<ArticleSummary, "tldr" | "points"> {
	const output = (isPartial ? text.replace(/\n-\s*$/, "") : text).trim();
	const lines = output.split("\n");
	const first = Math.max(
		0,
		lines.findIndex((line) => line.startsWith("- ")),
	);
	const tldr = lines.slice(0, first).join("\n").trim();
	const rest = lines.slice(first).filter((line) => line.trim());
	if (!tldr || !rest.every((line) => line.startsWith("- "))) {
		return { tldr: output, points: [] };
	}
	return { tldr, points: rest.map((line) => line.slice(2).trim()) };
}

/** A part of a discussion summary: a run of "- " points, or another line,
    such as the one that names the corrections. */
export type DiscussionBlock = { points: string[] } | { line: string };

/** A discussion summary as written: its viewpoints, then the line that
    introduces the corrections and their list (prompts/discussion_summary.md).
    As in `splitSummary`, a stream's last point just started is left out. */
export function discussionBlocks(
	text: string,
	{ isPartial = false } = {},
): DiscussionBlock[] {
	// Its first line starts a point too.
	const output = (isPartial ? text.replace(/(^|\n)-\s*$/, "") : text).trim();
	const blocks: DiscussionBlock[] = [];
	for (const line of output.split("\n")) {
		if (!line.trim()) continue;
		const last = blocks.at(-1);
		if (!line.startsWith("- ")) blocks.push({ line: line.trim() });
		else if (last && "points" in last) last.points.push(line.slice(2).trim());
		else blocks.push({ points: [line.slice(2).trim()] });
	}
	return blocks;
}

/** The name of the language `tag` in the interface language `language`,
    as Settings names it and as a sentence writes it: "Portuguese (Brazil)",
    "français". A tag the browser doesn't name is shown as is. */
export function languageName(tag: string, language: string): string {
	try {
		const names = new Intl.DisplayNames(language, {
			type: "language",
			fallback: "none",
			languageDisplay: "standard",
		});
		return names.of(tag) ?? tag;
	} catch {
		return tag;
	}
}

/** The language tag a new summary is written in: the output language, or
    the interface language it follows, English for Automatic as on the
    server. */
export function outputTag(settings: Settings | undefined): string | undefined {
	const language = settings?.ai_output_language;
	if (!language) return undefined;
	if (language !== "interface") return language.tag;
	const shown = settings.interface_language;
	return shown === "auto" ? "en" : shown;
}

/** A call's size as the card says it: "970,838 tokens · $0.49", tokens only
    when its cost is unknown. */
export function sizeLabel(size: SummarySize, locale: string): string {
	const tokens = plural("discussion.tokens", size.tokens, {
		count: new Intl.NumberFormat(locale).format(size.tokens),
	});
	return size.cost === null
		? tokens
		: `${tokens} · ${formatUsd(size.cost, locale)}`;
}
