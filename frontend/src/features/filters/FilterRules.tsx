// SPDX-License-Identifier: AGPL-3.0-only

import {
	type FormEvent,
	useId,
	useLayoutEffect,
	useRef,
	useState,
} from "react";
import type { Rule, RuleChange } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import {
	Dialog,
	DialogActions,
	DialogQuestion,
	DialogTrigger,
} from "../../ui/Dialog";
import { PlusIcon } from "../../ui/icons/icons";
import { Menu, MenuItem, MenuTrigger } from "../../ui/Menu";
import { Picker } from "../../ui/Picker";
import { Switch } from "../../ui/Switch";
import { Tags } from "../../ui/Tags";
import { TextField } from "../../ui/TextField";
import settings from "../settings/Settings.module.css";
import { useSources } from "../sources/useSources";
import styles from "./Filters.module.css";
import {
	daysOf,
	hiddenCountLabel,
	RULE_KINDS,
	type RuleKind,
	ruleName,
	type ScopeId,
	scopeChips,
	scopeChoices,
	withScope,
} from "./filters";
import {
	useAddRule,
	useChangeRule,
	useDeleteRule,
	useRules,
} from "./useFilters";

type Save = (
	change: RuleChange | ((rule: Rule) => RuleChange),
) => Promise<unknown>;

/** Settings › Fetching & filters › Filter rules: each rule with its switch,
    parameters, scope and recent count, in the order they are tried, then Add
    rule. `onSaved` runs as each change is saved. */
export function FilterRules({ onSaved }: { onSaved: () => void }) {
	const rules = useRules();
	const addRef = useRef<HTMLDivElement>(null);
	// The focus goes to a new rule's first field, and from a deleted rule's
	// card, once it is gone with its dialog, to Add rule.
	const focus = useRef<{ to: "rule" | "add"; id: number } | null>(null);
	useLayoutEffect(() => {
		if (!focus.current) return;
		const { to, id } = focus.current;
		const card = document.getElementById(`rule-${id}`);
		const element =
			to === "rule"
				? card?.querySelector<HTMLElement>("input:not([role=switch])")
				: !card && addRef.current?.querySelector("button");
		if (element) {
			focus.current = null;
			// After the dialog's own cleanup, which makes the page inert until
			// its effects end.
			requestAnimationFrame(() => element.focus());
		}
	});
	const add = useAddRule((rule) => {
		focus.current = { to: "rule", id: rule.id };
		onSaved();
	});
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
	return (
		<>
			{rules.data.map((rule) => (
				<RuleCard
					key={rule.id}
					rule={rule}
					onSaved={onSaved}
					onDeleted={() => {
						focus.current = { to: "add", id: rule.id };
						onSaved();
					}}
				/>
			))}
			<div ref={addRef}>
				<MenuTrigger>
					<Button isPending={add.isPending}>
						<PlusIcon />
						{t("filters.add")}
					</Button>
					<Menu onAction={(kind) => add.mutate(kind as RuleKind)}>
						{RULE_KINDS.map((kind) => (
							<MenuItem key={kind} id={kind}>
								{ruleName(kind)}
							</MenuItem>
						))}
					</Menu>
				</MenuTrigger>
			</div>
		</>
	);
}

function RuleCard({
	rule,
	onSaved,
	onDeleted,
}: {
	rule: Rule;
	onSaved: () => void;
	onDeleted: () => void;
}) {
	const id = useId();
	const save: Save = useChangeRule(rule.id, onSaved);
	const sources = useSources().data ?? [];
	// From the saved scope, which already has a change the page doesn't show.
	const setScope = (chip: ScopeId, add: boolean) =>
		void save((current) => ({
			scope: withScope(current.scope, chip, add),
		})).catch(noop);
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
					{!rule.enabled && <p className={settings.help}>{t("filters.off")}</p>}
					{(rule.enabled || rule.hidden > 0) && (
						<p className={settings.help}>{hiddenCountLabel(rule.hidden)}</p>
					)}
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
			<div className={styles.field}>
				<span id={`${id}-scope`} className={styles.fieldLabel}>
					{t("filters.scope")}
				</span>
				<Tags
					aria-labelledby={`${id}-scope`}
					items={scopeChips(rule.scope, sources)}
					empty={t("filters.scope.all")}
					onRemove={(chip) => setScope(chip, false)}
				/>
				<Picker
					label={t("filters.scope.add")}
					aria-describedby={`${id}-scope ${id}-name`}
					placeholder={t("filters.scope.add")}
					options={scopeChoices(rule.scope, sources)}
					onPick={(chip) => setScope(chip, true)}
				/>
			</div>
			<div className={styles.ruleEnd}>
				<DeleteRule rule={rule} nameId={`${id}-name`} onDeleted={onDeleted} />
			</div>
		</section>
	);
}

/** The days of Too old when first seen, saved on Enter or on leaving the
    field; a value sent, or saved and not shown yet, isn't sent again. */
function DaysField({ days, save }: { days: number; save: Save }) {
	const [typed, setTyped] = useState<string | null>(null);
	const [error, setError] = useState<string | null>(null);
	// The value last sent stands for the rule while the page still shows the
	// days it was sent from: leaving the field before the answer shows would
	// otherwise send it again.
	const sent = useRef<{ from: number; value: number } | null>(null);
	const value = typed ?? String(days);
	const parsed = daysOf(value);
	const commit = () => {
		const current = sent.current?.from === days ? sent.current.value : days;
		if (parsed === null || parsed === current) return;
		const mine = { from: days, value: parsed };
		sent.current = mine;
		save({ params: { days: parsed } }).then(
			() => setTyped(null),
			(failure: Error) => {
				// A refused value can be sent again; a later one stands.
				if (sent.current === mine) sent.current = null;
				setError(failure.message);
			},
		);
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

/** Delete, after asking whether the articles the rule hid are shown again.
    The count can be older than the rule's last hits, so a delete that keeps
    nothing hidden on purpose still restores. */
function DeleteRule({
	rule,
	nameId,
	onDeleted,
}: {
	rule: Rule;
	/** The rule's name, which describes the button. */
	nameId: string;
	onDeleted: () => void;
}) {
	const remove = useDeleteRule(rule.id, onDeleted);
	const hid = rule.hidden > 0;
	return (
		<DialogTrigger onOpenChange={(open) => open && remove.reset()}>
			<Button variant="quiet" aria-describedby={nameId}>
				{t("filters.delete")}
			</Button>
			<Dialog title={t("filters.deleteTitle")} role="alertdialog">
				{(close) => (
					<>
						<DialogQuestion>
							{hid
								? t("filters.deleteHid", { count: rule.hidden })
								: t("filters.deleteNothing")}
						</DialogQuestion>
						{remove.isError && (
							<p className={settings.formError}>{remove.error.message}</p>
						)}
						<DialogActions>
							<Button onPress={close}>{t("dialog.cancel")}</Button>
							{hid && (
								<Button
									onPress={() => remove.mutate(false, { onSuccess: close })}
									isPending={remove.isPending && remove.variables === false}
								>
									{t("filters.deleteKeep")}
								</Button>
							)}
							<Button
								variant="danger"
								onPress={() => remove.mutate(true, { onSuccess: close })}
								isPending={remove.isPending && remove.variables === true}
							>
								{hid ? t("filters.deleteRestore") : t("filters.delete")}
							</Button>
						</DialogActions>
					</>
				)}
			</Dialog>
		</DialogTrigger>
	);
}

function noop() {}
