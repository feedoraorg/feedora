import type { InfiniteData } from "@tanstack/react-query";
import type {
	HiddenPage,
	NewRule,
	Rule,
	Scope,
	Source,
} from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";
import type { Option } from "../../ui/Option";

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

/** The loaded pages of Recently hidden without the article `id`, each
    counting one fewer; the same pages when none holds it. */
export function withoutItem(
	data: InfiniteData<HiddenPage, string | null>,
	id: number,
): InfiniteData<HiddenPage, string | null> {
	const holds = (page: HiddenPage) => page.items.some((item) => item.id === id);
	if (!data.pages.some(holds)) return data;
	return {
		...data,
		pages: data.pages.map((page) => ({
			...page,
			items: holds(page)
				? page.items.filter((item) => item.id !== id)
				: page.items,
			total: Math.max(page.total - 1, 0),
		})),
	};
}

/** The kinds of rules, in the order Add rule offers them. */
export const RULE_KINDS = [
	"max_age",
	"title_pattern",
	"domain",
] as const satisfies readonly RuleKind[];

/** A new rule's parameters: the spec's defaults. */
export const NEW_PARAMS: { [K in RuleKind]: NewRule["params"] } = {
	max_age: { days: 14 },
	title_pattern: { terms: [] },
	domain: { domains: [] },
};

/** "Hid 3 articles in the last 30 days". */
export function hiddenCountLabel(count: number): string {
	if (count === 0) return t("filters.hidden.none");
	return plural("filters.hidden", count);
}

export const MAX_DAYS = 3650;

/** The whole number of days typed, or null when it isn't one the API takes. */
export function daysOf(typed: string): number | null {
	const value = typed.trim();
	if (!/^\d{1,4}$/.test(value)) return null;
	const days = Number(value);
	return days >= 1 && days <= MAX_DAYS ? days : null;
}

type SourceKind = Scope["kinds"][number];
const SOURCE_KINDS = [
	"rss",
	"hn",
	"youtube",
	"x",
	"facebook",
	"web",
] as const satisfies readonly SourceKind[];

/** A scope entry as a chip id: `kind:hn` or `source:3`. */
export type ScopeId = `kind:${SourceKind}` | `source:${number}`;

/** A scope's chips: its kinds, then its sources by name. A source deleted
    meanwhile still shows, as its id still limits the rule. */
export function scopeChips(
	scope: Scope,
	sources: readonly Pick<Source, "id" | "title">[],
): Option<ScopeId>[] {
	const titles = new Map(sources.map((s) => [s.id, s.title]));
	return [
		...scope.kinds.map((kind) => ({
			id: `kind:${kind}` as const,
			label: t(`filters.scope.${kind}`),
		})),
		...scope.sources.map((id) => ({
			id: `source:${id}` as const,
			label: titles.get(id) ?? t("filters.scope.deleted"),
		})),
	];
}

/** What can still be added to a scope: the other kinds, then the other
    sources. */
export function scopeChoices(
	scope: Scope,
	sources: readonly Pick<Source, "id" | "title">[],
): Option<ScopeId>[] {
	return [
		...SOURCE_KINDS.filter((kind) => !scope.kinds.includes(kind)).map(
			(kind) => ({
				id: `kind:${kind}` as const,
				label: t(`filters.scope.${kind}`),
			}),
		),
		...sources
			.filter((source) => !scope.sources.includes(source.id))
			.map((source) => ({
				id: `source:${source.id}` as const,
				label: source.title,
			})),
	];
}

/** The scope with the chip `id` added, or removed. */
export function withScope(scope: Scope, id: ScopeId, add: boolean): Scope {
	const [type, value] = id.split(":") as ["kind" | "source", string];
	if (type === "kind") {
		const kind = value as SourceKind;
		const kinds = scope.kinds.filter((k) => k !== kind);
		return { ...scope, kinds: add ? [...kinds, kind] : kinds };
	}
	const source = Number(value);
	const ids = scope.sources.filter((s) => s !== source);
	return { ...scope, sources: add ? [...ids, source] : ids };
}
