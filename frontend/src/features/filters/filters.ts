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

/** "Hid 3 articles in the last 30 days". */
export function hiddenCountLabel(count: number): string {
	if (count === 0) return t("filters.hidden.none");
	if (count === 1) return t("filters.hidden.one");
	return t("filters.hidden.many", { count });
}

export const MAX_DAYS = 3650;

/** The whole number of days typed, or null when it isn't one the API takes. */
export function daysOf(typed: string): number | null {
	const value = typed.trim();
	if (!/^\d{1,4}$/.test(value)) return null;
	const days = Number(value);
	return days >= 1 && days <= MAX_DAYS ? days : null;
}
