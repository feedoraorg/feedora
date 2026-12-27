// SPDX-License-Identifier: AGPL-3.0-only

import {
	RadioGroup as AriaRadioGroup,
	FieldError,
	Label,
	Radio,
	Text,
} from "react-aria-components";
import field from "./Field.module.css";
import type { Option } from "./Option";
import styles from "./RadioGroup.module.css";

export type RadioGroupProps<K extends string> = {
	label: string;
	options: readonly Option<K>[];
	/** null for no choice, which keeps the group controlled. */
	value?: K | null;
	defaultValue?: K;
	onChange?: (value: K) => void;
	description?: string;
	errorMessage?: string;
	isInvalid?: boolean;
	isDisabled?: boolean;
	isRequired?: boolean;
	name?: string;
	orientation?: "vertical" | "horizontal";
};

/** A single choice among a few options, all visible. */
export function RadioGroup<K extends string>({
	label,
	options,
	onChange,
	description,
	errorMessage,
	...props
}: RadioGroupProps<K>) {
	return (
		<AriaRadioGroup
			{...props}
			// Values come from `options`, so they are of type K.
			onChange={(value) => onChange?.(value as K)}
			className={`${field.field} ${styles.group}`}
		>
			<Label className={field.label}>{label}</Label>
			<div className={styles.options}>
				{options.map((option) => (
					<Radio key={option.id} value={option.id} className={styles.radio}>
						{option.label}
					</Radio>
				))}
			</div>
			{description && (
				<Text slot="description" className={field.description}>
					{description}
				</Text>
			)}
			<FieldError className={field.error}>{errorMessage}</FieldError>
		</AriaRadioGroup>
	);
}
