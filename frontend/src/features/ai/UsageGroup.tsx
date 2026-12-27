// SPDX-License-Identifier: AGPL-3.0-only

import { useId, useState } from "react";
import { useLocale } from "react-aria-components";
import type { MonthUsage } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Select } from "../../ui/Select";
import { Group, Row } from "../settings/Rows";
import rows from "../settings/Settings.module.css";
import styles from "./Usage.module.css";
import {
	type Counts,
	costLabel,
	kindName,
	monthName,
	monthTotal,
	useUsage,
} from "./usage";

/** The usage table: one month at a time, from this month back 5, by model
    setting. */
export function UsageGroup() {
	const query = useUsage();
	const usage = query.data;
	const { locale } = useLocale();
	const [chosen, setChosen] = useState<string | null>(null);
	const month =
		usage?.months.find((m) => m.month === chosen) ?? usage?.months[0];
	if (!usage || !month) {
		return (
			query.isError && (
				<Group title={t("usage.title")}>
					<div className={rows.failed}>
						<p>{t("usage.failed", { error: query.error.message })}</p>
						<Button onPress={() => void query.refetch()}>
							{t("list.retry")}
						</Button>
					</div>
				</Group>
			)
		);
	}
	return (
		<Group title={t("usage.title")} description={t("usage.help")}>
			<Row label={t("usage.month")}>
				{(labels) => (
					<Select
						{...labels}
						options={usage.months.map((m) => ({
							id: m.month,
							label: monthName(m.month, locale),
						}))}
						value={month.month}
						onChange={setChosen}
					/>
				)}
			</Row>
			<UsageTable month={month} locale={locale} />
		</Group>
	);
}

function UsageTable({ month, locale }: { month: MonthUsage; locale: string }) {
	const numbers = new Intl.NumberFormat(locale);
	const caption = useId();
	const line = (usage: Counts, name: string) => (
		<tr key={name}>
			<th scope="row">{name}</th>
			<td>{numbers.format(usage.calls)}</td>
			<td>{costLabel(usage, locale)}</td>
			<td>{numbers.format(usage.tokens_in)}</td>
			<td>{numbers.format(usage.tokens_out)}</td>
		</tr>
	);
	return (
		// Focusable, so that a narrow screen's keyboard can scroll it sideways.
		<section
			className={styles.scroll}
			aria-labelledby={caption}
			// biome-ignore lint/a11y/noNoninteractiveTabindex: a scrollable region
			tabIndex={0}
		>
			<table className={styles.table}>
				<caption id={caption} className={styles.caption}>
					{monthName(month.month, locale)}
				</caption>
				<thead>
					<tr>
						<th scope="col">{t("usage.feature")}</th>
						<th scope="col">{t("usage.calls")}</th>
						{/* Before the tokens, so a phone shows it without scrolling. */}
						<th scope="col">{t("usage.cost")}</th>
						<th scope="col">{t("usage.tokensIn")}</th>
						<th scope="col">{t("usage.tokensOut")}</th>
					</tr>
				</thead>
				<tbody>
					{month.models.map((usage) => line(usage, kindName(usage.kind)))}
				</tbody>
				<tfoot>{line(monthTotal(month), t("usage.total"))}</tfoot>
			</table>
		</section>
	);
}
