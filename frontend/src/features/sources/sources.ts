// SPDX-License-Identifier: AGPL-3.0-only

import type { DeletePreview, Source } from "../../lib/apiTypes";
import { listOf, plural, sentences, t } from "../../lib/i18n";
import { isoDate } from "../../lib/time";

export const SOURCES_KEY = ["sources"] as const;

/** What replaces the credentials of a URL the server sends (core/http.py). */
export const MASK = "***";

const DAY = 24 * 60 * 60 * 1000;

/** How long every fetch of a source must have failed before it shows a
    warning. */
export const WARNING_AFTER = 3 * DAY;
/** A refused password doesn't mend itself: long enough for a second refusal,
    in case the first was the mail server's hiccup. */
export const REFUSED_AFTER = DAY / 24;

/** Whether the sidebar lists the source: Saved pages only while it holds an
    article (`last_new_at` is null while it holds none). */
export function isListed(
	source: Pick<Source, "kind" | "last_new_at">,
): boolean {
	return source.kind !== "pages" || source.last_new_at !== null;
}

/** A source's name as shown: Saved pages, until renamed, is named in the
    interface language; the server stores its English name. */
export function sourceName(
	source: Pick<Source, "kind" | "custom_title" | "title">,
): string {
	return source.kind === "pages" && source.custom_title === null
		? t("sources.savedPages")
		: source.title;
}

/** An article's source as its row and the reader name it: a mail folder
    with the email's sender after it ("Newsletters · Weekly Bytes"). */
export function withSender(
	name: string,
	source: { sender?: string | null },
): string {
	return source.sender ? `${name} · ${source.sender}` : name;
}

export type SourceState =
	"turnedOff" | "failing" | "signedOut" | "changed" | "paused" | "gone";

/** The state a source shows next to its name, if any, at time `now`.
    `changed`: its page answers, but the rules find no article on it any
    more. `signedOut`: read through the signed-in browser, its page asks to
    sign in again. `turnedOff`: this version turned its site off. */
export function sourceState(
	source: Pick<
		Source,
		"status" | "error_since" | "rules" | "turned_off" | "login_refused"
	>,
	now: number,
): SourceState | null {
	if (source.turned_off) return "turnedOff";
	if (source.status !== "active") return source.status;
	const since = source.error_since && Date.parse(source.error_since);
	const after = source.login_refused ? REFUSED_AFTER : WARNING_AFTER;
	if (since && now - since >= after) return "failing";
	if (source.rules?.signed_out_since) return "signedOut";
	return source.rules?.changed_since ? "changed" : null;
}

/** Whether a source brings nothing until it is looked at: it can't be
    fetched, its site signed the browser out or is turned off, or its page
    changed. */
export function isUnfetched(state: SourceState | null): boolean {
	return (
		state === "failing" ||
		state === "signedOut" ||
		state === "changed" ||
		state === "turnedOff"
	);
}

/** For how many whole days every fetch of the source has failed. */
export function failingDays(
	source: Pick<Source, "error_since">,
	now: number,
): number {
	const since = source.error_since && Date.parse(source.error_since);
	return since ? Math.max(0, Math.floor((now - since) / DAY)) : 0;
}

/** "Last new article: N days ago" at time `now`, for a quiet feed. */
export function lastNewLabel(
	lastNewAt: string | null,
	now: number,
	timeZone: string,
): string {
	if (!lastNewAt) return t("sourceDetails.lastNew.none");
	const dayOf = (at: string) => Date.parse(isoDate(at, timeZone)) / DAY;
	const days = Math.max(
		0,
		dayOf(new Date(now).toISOString()) - dayOf(lastNewAt),
	);
	if (days === 0) return t("sourceDetails.lastNew.today");
	return plural("sourceDetails.lastNew", days);
}

/** What deleting a source deletes, as the confirmation says it. */
export function deleteSummary(
	{ articles, starred, highlights, searches, feeds }: DeletePreview,
	locale: string,
): string {
	return sentences(
		articleSummary(articles, starred),
		highlights > 0 &&
			t("sourceDetails.delete.highlights", {
				count: highlights.toLocaleString(locale),
			}),
		searches.length > 0 &&
			t("sourceDetails.delete.searches", { names: listOf(searches) }),
		feeds > 0 && t("sourceDetails.delete.feeds", { count: feeds }),
	);
}

function articleSummary(articles: number, starred: number): string {
	if (articles === 0) return t("sourceDetails.delete.nothing");
	const count = plural("sourceDetails.delete", articles);
	const what =
		starred === 0
			? count
			: plural("sourceDetails.delete.starred", starred, { what: count });
	return t("sourceDetails.delete.body", { what });
}

/** Where a signed-out source's Sign in opens: its page, or its site's home
    when the address shown hides a password, which can't be opened. */
export function signInUrl(url: string): string {
	if (!url.includes(MASK)) return url;
	try {
		return `${new URL(url).origin}/`;
	} catch {
		return url;
	}
}
