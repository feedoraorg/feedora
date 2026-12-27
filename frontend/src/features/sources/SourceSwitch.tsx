// SPDX-License-Identifier: AGPL-3.0-only

import { Switch } from "../../ui/Switch";
import styles from "./SourceDetails.module.css";

/** A switch of Source details with its help under it (product §2): Show in
    Stream, Summarize new articles automatically. */
export function SourceSwitch({
	id,
	label,
	help,
	isSelected,
	onChange,
}: {
	/** Unique on the page: it names the help. */
	id: string;
	label: string;
	help: string;
	isSelected: boolean;
	onChange: (isSelected: boolean) => void;
}) {
	return (
		<div className={styles.field}>
			<Switch
				isSelected={isSelected}
				aria-describedby={`${id}-help`}
				onChange={onChange}
			>
				{label}
			</Switch>
			<span id={`${id}-help`} className={styles.help}>
				{help}
			</span>
		</div>
	);
}
