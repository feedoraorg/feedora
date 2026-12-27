// SPDX-License-Identifier: AGPL-3.0-only

import { useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";
import type { ProposedFeed } from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";

export const DISCOVERY_KEY = ["feed-discovery"] as const;

/** How often the dialog asks how an analysis under way goes. */
const POLL_MS = 1_000;

/** Where an analysis is sent and the latest proposal: asked again while its
    analysis runs in the background. */
export function useDiscovery(enabled: boolean) {
	return useQuery({
		queryKey: DISCOVERY_KEY,
		queryFn: ({ signal }) => api("get", "/api/sources/discover", { signal }),
		enabled,
		refetchInterval: (query) =>
			query.state.data?.proposal?.status === "running" ? POLL_MS : false,
	});
}

/** What the rules found, in a line: "24 articles on this page, with dates
    and authors · more pages". */
export function foundLine(
	feed: Pick<ProposedFeed, "count" | "fields" | "has_next">,
	locale: string,
): string {
	const count = plural("discovery.count", feed.count, {
		count: feed.count.toLocaleString(locale),
	});
	const fields = new Intl.ListFormat(locale, { type: "conjunction" }).format(
		feed.fields.map((field) => t(`discovery.field.${field}`)),
	);
	const found = feed.fields.length
		? t("discovery.with", { count, fields })
		: count;
	return feed.has_next ? `${found} · ${t("discovery.morePages")}` : found;
}

/** The warning for a list without dates, whose articles all arrive unread:
    nothing is marked read for the reader. */
export function undatedLine(
	feed: Pick<ProposedFeed, "count" | "fields">,
	locale: string,
): string | null {
	if (feed.fields.includes("date")) return null;
	return plural("discovery.undated", feed.count, {
		count: feed.count.toLocaleString(locale),
	});
}

/** What the list's articles will contain, from the pages of two of them. */
export function contentLine(samples: ProposedFeed["samples"]): string {
	if (samples.some((sample) => sample.content === "paywall"))
		return t("discovery.content.paywall");
	if (samples.some((sample) => sample.content === "page"))
		return t("discovery.content.page");
	return t("discovery.content.none");
}
