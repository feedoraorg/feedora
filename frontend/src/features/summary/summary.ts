// SPDX-License-Identifier: AGPL-3.0-only

import type { ArticleSummary, Settings } from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";
import { formatUsd } from "../ai/usage";
import type { SummarySize } from "./useSummarize";

/** The stored article summary as Markdown: its TL;DR, then its key points
    as a list, as the model wrote them. */
export function summaryMarkdown({
	tldr,
	points,
}: Pick<ArticleSummary, "tldr" | "points">): string {
	const list = points.map((point) => `- ${point}`).join("\n");
	return list ? `${tldr}\n\n${list}` : tldr;
}

/** A summary being streamed, as Markdown: its last point just started, a
    lone "-", is left out until its text comes, so no empty point shows. */
export function streamedMarkdown(text: string): string {
	return text.replace(/(^|\n)[-*+]\s*$/, "");
}

const LIST_ITEM = /^\s*(?:[-*+]|\d+[.)])\s/;
const FENCE = /^ {0,3}(`{3,}|~{3,})/;

/** A summary's Markdown as the model meant it, and whole: a line that
    starts at the margin right after a list, such as "Corrections and
    context:", starts a paragraph of its own, where Markdown would add it
    to the last point (a lazy continuation line), and a code block left
    open is closed, so what follows it, once copied, stays out of it. */
export function separatedBlocks(markdown: string): string {
	const lines: string[] = [];
	let fence: string | null = null;
	let listed = false;
	for (const line of markdown.split(/\r\n?|\n/)) {
		const marker = FENCE.exec(line)?.[1];
		if (fence !== null) {
			// A fence closes with its own character, at least as many times.
			if (marker && marker[0] === fence[0] && marker.length >= fence.length) {
				fence = null;
			}
		} else {
			if (listed && /^\S/.test(line) && !LIST_ITEM.test(line)) {
				lines.push("");
			}
			fence = marker ?? null;
		}
		listed = fence === null && LIST_ITEM.test(line);
		lines.push(line);
	}
	if (fence !== null) lines.push(fence);
	return lines.join("\n");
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
    the interface language it follows; on Automatic, the one a browser saved
    last, else English, as on the server. */
export function outputTag(settings: Settings | undefined): string | undefined {
	const language = settings?.ai_output_language;
	if (!language) return undefined;
	if (language !== "interface") return language.tag;
	const shown = settings.interface_language;
	return shown === "auto" ? (settings.automatic_language ?? "en") : shown;
}

/** What a summary of the article would cost, asked of the server. */
export const summarySizeKey = (id: number) => ["summary-size", id] as const;

export type SummaryDetail = Settings["summary_detail"];

/** The Summary detail setting's levels, shortest first. */
export const SUMMARY_DETAILS: readonly SummaryDetail[] = [
	"short",
	"medium",
	"long",
];

/** A detail level's name, as Settings and the card's note show it. */
export function detailLabel(detail: SummaryDetail): string {
	switch (detail) {
		case "short":
			return t("models.detailShort");
		case "medium":
			return t("models.detailMedium");
		case "long":
			return t("models.detailLong");
	}
}

/** A call's size as the card says it: "970,838 tokens, $0.49", tokens only
    when its cost is unknown. */
export function sizeLabel(size: SummarySize, locale: string): string {
	const tokens = plural("discussion.tokens", size.tokens, {
		count: new Intl.NumberFormat(locale).format(size.tokens),
	});
	return size.cost === null
		? tokens
		: `${tokens}, ${formatUsd(size.cost, locale)}`;
}
