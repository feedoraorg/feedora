import { type FormEvent, useId, useRef, useState } from "react";
import type { Rule, RuleChange } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Switch } from "../../ui/Switch";
import { Tags } from "../../ui/Tags";
import { TextField } from "../../ui/TextField";
import settings from "../settings/Settings.module.css";
import styles from "./Filters.module.css";
import { daysOf, hiddenCountLabel, ruleName } from "./filters";
import { useChangeRule, useRules } from "./useFilters";

type Save = (
	change: RuleChange | ((rule: Rule) => RuleChange),
) => Promise<unknown>;

/** Settings › Sources & filters › Filter rules: each rule with its switch,
    parameters and recent count, in the order they are tried. `onSaved` runs
    as each change is saved. */
export function FilterRules({ onSaved }: { onSaved: () => void }) {
	const rules = useRules();
	if (!rules.data) {
		return (
			rules.isError && (
				<div className={styles.empty}>
					<p>{rules.error.message}</p>
					<Button onPress={() => void rules.refetch()}>
						{t("list.retry")}
					</Button>
				</div>
			)
		);
	}
	return rules.data.map((rule) => (
		<RuleCard key={rule.id} rule={rule} onSaved={onSaved} />
	));
}

function RuleCard({ rule, onSaved }: { rule: Rule; onSaved: () => void }) {
	const id = useId();
	const save: Save = useChangeRule(rule.id, onSaved);
	return (
		<section
			id={`rule-${rule.id}`}
			className={`${settings.card} ${styles.rule}`}
			aria-labelledby={`${id}-name`}
		>
			<div className={styles.ruleHead}>
				<div>
					<h4 id={`${id}-name`} className={settings.label}>
						{ruleName(rule.kind)}
					</h4>
					<p id={`${id}-help`} className={settings.help}>
						{t(`filters.help.${rule.kind}`)}
					</p>
					<p className={settings.help}>{hiddenCountLabel(rule.hidden)}</p>
				</div>
				<Switch
					aria-label={t("filters.onFor", { rule: ruleName(rule.kind) })}
					aria-describedby={`${id}-help`}
					isSelected={rule.enabled}
					onChange={() =>
						void save((current) => ({ enabled: !current.enabled })).catch(noop)
					}
				>
					{t("filters.on")}
				</Switch>
			</div>
			{"days" in rule.params && (
				<DaysField days={rule.params.days} save={save} />
			)}
			{"terms" in rule.params && (
				<EntriesField
					entries={rule.params.terms}
					label={t("filters.terms")}
					save={(terms) => save({ params: { terms } })}
				/>
			)}
			{"domains" in rule.params && (
				<EntriesField
					entries={rule.params.domains}
					label={t("filters.domains")}
					save={(domains) => save({ params: { domains } })}
				/>
			)}
		</section>
	);
}

/** The days of Too old when first seen, saved on Enter or on leaving the
    field; a value already being saved isn't sent again. */
function DaysField({ days, save }: { days: number; save: Save }) {
	const [typed, setTyped] = useState<string | null>(null);
	const [error, setError] = useState<string | null>(null);
	const saving = useRef<number | null>(null);
	const value = typed ?? String(days);
	const parsed = daysOf(value);
	const commit = () => {
		if (parsed === null || parsed === days || parsed === saving.current) return;
		saving.current = parsed;
		save({ params: { days: parsed } })
			.then(
				() => setTyped(null),
				(failure: Error) => setError(failure.message),
			)
			.finally(() => {
				saving.current = null;
			});
	};
	return (
		<form
			className={`${styles.field} ${styles.days}`}
			onSubmit={(event: FormEvent) => {
				event.preventDefault();
				commit();
			}}
		>
			<TextField
				label={t("filters.days")}
				description={t("filters.daysHelp")}
				value={value}
				onChange={(next) => {
					setTyped(next);
					setError(null);
				}}
				onBlur={commit}
				inputMode="numeric"
				isInvalid={parsed === null || error !== null}
				errorMessage={error ?? t("filters.daysInvalid")}
			/>
		</form>
	);
}

/** Keywords or domains: chips, and a field that adds one on Enter. The
    server checks it; its refusal shows under the field, which keeps the
    text. */
function EntriesField({
	entries,
	label,
	save,
}: {
	entries: string[];
	label: string;
	save: (entries: string[]) => Promise<unknown>;
}) {
	const [typed, setTyped] = useState("");
	const [error, setError] = useState<string | null>(null);
	const [isSaving, setSaving] = useState(false);
	const update = (next: string[], clear: boolean) => {
		setSaving(true);
		save(next)
			.then(
				() => {
					setError(null);
					if (clear) setTyped("");
				},
				(failure: Error) => setError(failure.message),
			)
			.finally(() => setSaving(false));
	};
	const submit = (event: FormEvent) => {
		event.preventDefault();
		if (typed.trim() && !isSaving) update([...entries, typed.trim()], true);
	};
	return (
		<form className={styles.field} onSubmit={submit}>
			<TextField
				label={label}
				value={typed}
				onChange={(value) => {
					setTyped(value);
					setError(null);
				}}
				placeholder={t("filters.addEntry")}
				autoComplete="off"
				spellCheck="false"
				isInvalid={error !== null}
				errorMessage={error ?? undefined}
			/>
			<Tags
				aria-label={label}
				items={entries.map((entry) => ({ id: entry, label: entry }))}
				empty={t("filters.noEntries")}
				onRemove={(entry) => {
					// Each change starts from the saved list.
					if (!isSaving) {
						update(
							entries.filter((e) => e !== entry),
							false,
						);
					}
				}}
			/>
		</form>
	);
}

function noop() {}
