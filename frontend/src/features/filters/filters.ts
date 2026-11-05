import type { InfiniteData } from "@tanstack/react-query";
import type { HiddenPage, Rule } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";

export const RULES_KEY = ["filter-rules"] as const;
export const HIDDEN_KEY = ["hidden"] as const;

export type RuleKind = Rule["kind"];

/** A rule's name, after its kind. */
export function ruleName(kind: RuleKind): string {
	return t(`filters.kind.${kind}`);
}

/** The rule that hid an article, as Recently hidden names it: null while the
    rules load. */
export function hiddenBy(
	ruleId: number | null,
	rules: readonly Rule[] | undefined,
): string | null {
	if (ruleId === null) return t("filters.deletedRule");
	if (!rules) return null;
	const rule = rules.find((r) => r.id === ruleId);
	return rule ? ruleName(rule.kind) : t("filters.deletedRule");
}

/** The loaded pages of Recently hidden without the article `id`. */
export function withoutItem(
	data: InfiniteData<HiddenPage, string | null>,
	id: number,
): InfiniteData<HiddenPage, string | null> {
	return {
		...data,
		pages: data.pages.map((page) =>
			page.items.some((item) => item.id === id)
				? { ...page, items: page.items.filter((item) => item.id !== id) }
				: page,
		),
	};
}
