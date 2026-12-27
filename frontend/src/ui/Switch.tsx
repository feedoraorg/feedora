// SPDX-License-Identifier: AGPL-3.0-only

import {
	Switch as AriaSwitch,
	type SwitchProps as AriaSwitchProps,
} from "react-aria-components";
import styles from "./Switch.module.css";

export type SwitchProps = Omit<AriaSwitchProps, "className" | "style"> & {
	/** The visible label, before the switch; none when a settings row names
	    it through `aria-labelledby`. */
	children?: string;
};

export function Switch({ children, ...props }: SwitchProps) {
	return (
		<AriaSwitch {...props} className={styles.switch}>
			{children}
			<span className={styles.track} />
		</AriaSwitch>
	);
}
