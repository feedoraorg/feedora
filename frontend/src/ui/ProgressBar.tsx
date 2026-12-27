// SPDX-License-Identifier: AGPL-3.0-only

import { useId } from "react";
import { useLocale } from "react-aria-components";
import styles from "./ProgressBar.module.css";

/** A labelled bar for work that reports how much is done, `value` from 0 to
    1: the native element, which needs none of React Aria's code. */
export function ProgressBar({
	label,
	value,
}: {
	label: string;
	value: number;
}) {
	const id = useId();
	const { locale } = useLocale();
	const percent = new Intl.NumberFormat(locale, { style: "percent" }).format(
		value,
	);
	return (
		<div className={styles.progress}>
			<div className={styles.top}>
				<label htmlFor={id}>{label}</label>
				<span className={styles.value} aria-hidden>
					{percent}
				</span>
			</div>
			<progress id={id} className={styles.bar} value={value} max={1}>
				{percent}
			</progress>
		</div>
	);
}
