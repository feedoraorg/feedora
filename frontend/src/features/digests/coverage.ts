// SPDX-License-Identifier: AGPL-3.0-only

import type { DigestRow, Estimate } from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";
import { formatDate } from "../../lib/time";

/** What the New digest dialog says a digest would cover, the count it takes
    first: "Covers 100 of 2,830 stories (2,855 unread articles): 46 with a
    section, 54 in brief.", then, on a line of its own, what it leaves out:
    "Not covered: 2,730 stories. Mark this digest as read, then write
    another." (product §8). */
export function coverage(
	found: Estimate,
	picked: boolean,
	locale: string,
): string[] {
	const number = new Intl.NumberFormat(locale);
	const covered = found.stories - found.left_out;
	const sections = covered - found.headlines;
	const articles = plural(
		picked ? "digests.articles.covered" : "digests.articles",
		found.articles,
		{ count: number.format(found.articles) },
	);
	const covers =
		found.left_out > 0
			? t("digests.coversOf", {
					count: number.format(covered),
					total: number.format(found.stories),
					articles,
				})
			: plural("digests.covers", covered, {
					count: number.format(covered),
					articles,
				});
	const split =
		found.headlines === 0
			? null
			: sections === 0
				? t("digests.allBrief")
				: t("digests.split", {
						sections: number.format(sections),
						briefs: number.format(found.headlines),
					});
	const first = split ? t("digests.covered", { covers, split }) : covers;
	// Picked's left out stay picked (product §8).
	const leftOut =
		found.left_out > 0 &&
		plural(
			picked ? "digests.leftOut.picked" : "digests.leftOut",
			found.left_out,
			{
				count: number.format(found.left_out),
			},
		);
	// Sentences end with a full stop in every interface language.
	return leftOut ? [`${first}.`, `${leftOut}.`] : [`${first}.`];
}

/** When a digest was written and how many articles it covers. */
export function digestMeta(
	digest: DigestRow,
	timeZone: string,
	locale: string,
): string {
	return `${formatDate(digest.created_at, timeZone, locale)} · ${plural(
		"digests.articles.covered",
		digest.articles,
	)}`;
}
