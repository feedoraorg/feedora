// SPDX-License-Identifier: AGPL-3.0-only

import type { ReactNode } from "react";
import {
	Checkbox as AriaCheckbox,
	type CheckboxProps as AriaCheckboxProps,
} from "react-aria-components";
import styles from "./Checkbox.module.css";
import { CheckIcon } from "./icons/icons";

export type CheckboxProps = Omit<AriaCheckboxProps, "className" | "style"> & {
	/** The visible label, after the box. */
	children: ReactNode;
};

export function Checkbox({ children, ...props }: CheckboxProps) {
	return (
		<AriaCheckbox {...props} className={styles.checkbox}>
			<span className={styles.box}>
				<CheckIcon />
			</span>
			<span className={styles.label}>{children}</span>
		</AriaCheckbox>
	);
}
