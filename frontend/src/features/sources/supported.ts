// SPDX-License-Identifier: AGPL-3.0-only

import type { SupportedSiteRow } from "../../lib/apiTypes";
import { hasMessage, t } from "../../lib/i18n";
import { matchKey } from "../../lib/names";

export type SupportedSite = SupportedSiteRow;

/** The groups of the Supported sites dialog, in its order. */
export const SITE_GROUPS = [
	"any",
	"direct",
	"best_effort",
	"browser",
	"mailbox",
] as const satisfies readonly SupportedSite["group"][];

/** A site's name: a brand's own, or in the interface language. */
export function siteName(site: Pick<SupportedSite, "id" | "name">): string {
	const key = `site.${site.id}.name`;
	return hasMessage(key) ? t(key) : site.name;
}

/** The sites whose name, example address or words hold `typed`. */
export function matchingSites(
	sites: readonly SupportedSite[],
	typed: string,
): SupportedSite[] {
	const wanted = matchKey(typed.trim());
	return sites.filter((site) =>
		[siteName(site), site.example, t(`site.${site.id}.add`)].some((text) =>
			matchKey(text).includes(wanted),
		),
	);
}
