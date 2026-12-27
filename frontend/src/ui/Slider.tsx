// SPDX-License-Identifier: AGPL-3.0-only

import styles from "./Slider.module.css";

/** A native range input: React Aria's Slider would add its code to the
    initial vendor chunk. Arrow keys move it by `step`, Page keys by a tenth. */
export function Slider({
	label,
	value,
	min = 0,
	max,
	step = 1,
	isDisabled = false,
	valueText,
	onChange,
}: {
	label: string;
	value: number;
	min?: number;
	max: number;
	step?: number;
	isDisabled?: boolean;
	/** What a screen reader says for the value, such as "3:12 of 11:30". */
	valueText: string;
	onChange: (value: number) => void;
}) {
	return (
		<input
			type="range"
			className={styles.slider}
			aria-label={label}
			aria-valuetext={valueText}
			min={min}
			max={max}
			step={step}
			disabled={isDisabled}
			value={value}
			onChange={(event) => onChange(event.currentTarget.valueAsNumber)}
			style={
				{
					"--fill": `${max > min ? ((value - min) / (max - min)) * 100 : 0}%`,
				} as object
			}
		/>
	);
}
