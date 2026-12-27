// SPDX-License-Identifier: AGPL-3.0-only

import { t } from "../../lib/i18n";
import { CheckIcon } from "../../ui/icons/icons";
import styles from "./PasswordRules.module.css";
import { PASSWORD_RULES, type PasswordRule } from "./passwordPolicy";

/** The rules of a new password, those met checked; the password field names
    the list with `aria-describedby={id}`. */
export function PasswordRules({
	id,
	broken,
}: {
	id: string;
	broken: Set<PasswordRule>;
}) {
	return (
		<ul id={id} className={styles.rules}>
			{PASSWORD_RULES.map((rule) => {
				const met = !broken.has(rule);
				return (
					<li key={rule} data-met={met || undefined}>
						{met ? <CheckIcon /> : <span className={styles.open} />}
						{t(`setup.rule.${rule}`)}{" "}
						<span className={styles.hidden}>
							{t(met ? "setup.ruleMet" : "setup.ruleNotMet")}
						</span>
					</li>
				);
			})}
		</ul>
	);
}
