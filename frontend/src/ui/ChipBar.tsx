import type { ReactNode } from "react";
import { ToggleButton, ToggleButtonGroup } from "react-aria-components";
import styles from "./ChipBar.module.css";

export type Chip<K extends string> = {
	id: K;
	label: string;
	/** Before the label, such as the sparkle of what a model writes. */
	icon?: ReactNode;
};

/** A row of chips, each opening its own panel, one at a time: pressing the
    open one closes it, so none may be open. On a narrow screen the row stays
    on one line and scrolls sideways. */
export function ChipBar<K extends string>({
	label,
	chips,
	selected,
	onChange,
}: {
	label: string;
	chips: readonly Chip<K>[];
	selected: K | null;
	onChange: (selected: K | null) => void;
}) {
	return (
		<ToggleButtonGroup
			aria-label={label}
			selectionMode="single"
			selectedKeys={selected === null ? [] : [selected]}
			// Keys come from `chips`, so they are of type K.
			onSelectionChange={(keys) => {
				const [key] = keys;
				onChange(key === undefined ? null : (key as K));
			}}
			className={styles.bar}
		>
			{chips.map((chip) => (
				<ToggleButton key={chip.id} id={chip.id} className={styles.chip}>
					{chip.icon}
					{chip.label}
				</ToggleButton>
			))}
		</ToggleButtonGroup>
	);
}
