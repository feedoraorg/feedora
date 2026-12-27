// SPDX-License-Identifier: AGPL-3.0-only

import { ToggleButton, ToggleButtonGroup } from "react-aria-components";
import type { Option } from "./Option";
import styles from "./SegmentedControl.module.css";

export type SegmentedControlProps<K extends string> = {
	/** The name of the choice, for assistive technology; or name it with
	    `aria-labelledby`, by a visible label. */
	label?: string;
	"aria-labelledby"?: string;
	"aria-describedby"?: string;
	options: readonly Option<K>[];
	value: K;
	onChange: (value: K) => void;
};

/** A single choice among two or three short options, as joined buttons, such
    as the list's Unread | All. One option is always selected. */
export function SegmentedControl<K extends string>({
	label,
	options,
	value,
	onChange,
	...props
}: SegmentedControlProps<K>) {
	return (
		<ToggleButtonGroup
			{...props}
			aria-label={label}
			selectionMode="single"
			disallowEmptySelection
			selectedKeys={[value]}
			// Keys come from `options`, so they are of type K.
			onSelectionChange={(keys) => {
				const [key] = keys;
				if (key !== undefined) onChange(key as K);
			}}
			className={styles.group}
		>
			{options.map((option) => (
				<ToggleButton key={option.id} id={option.id} className={styles.option}>
					{option.label}
				</ToggleButton>
			))}
		</ToggleButtonGroup>
	);
}
