// SPDX-License-Identifier: AGPL-3.0-only

import {
	Select as AriaSelect,
	Button,
	Collection,
	FieldError,
	Header,
	Label,
	ListBox,
	ListBoxItem,
	ListBoxSection,
	Popover,
	SelectValue,
	Text,
} from "react-aria-components";
import field from "./Field.module.css";
import { CheckIcon, ChevronDownIcon } from "./icons/icons";
import type { Option } from "./Option";
import { useOpenState } from "./openState";
import overlay from "./Popover.module.css";
import styles from "./Select.module.css";

export type OptionGroup<K extends string> = {
	id: string;
	/** Its heading; "" for a group without one, such as a first choice above
	    the headed ones. */
	label: string;
	options: readonly Option<K>[];
};

export type SelectProps<K extends string> = {
	/** The visible label; or name the select with `aria-labelledby`, or with
	    `aria-label` where its options say what it chooses. */
	label?: string;
	"aria-label"?: string;
	"aria-labelledby"?: string;
	"aria-describedby"?: string;
	/** The choices, or `groups` of them under a heading each. */
	options?: readonly Option<K>[];
	groups?: readonly OptionGroup<K>[];
	/** Shown until a choice is made. */
	placeholder?: string;
	/** null for no choice yet. */
	value?: K | null;
	defaultValue?: K;
	onChange?: (value: K) => void;
	description?: string;
	errorMessage?: string;
	isInvalid?: boolean;
	isDisabled?: boolean;
	isRequired?: boolean;
	name?: string;
};

function item<K extends string>(option: Option<K>) {
	return (
		<ListBoxItem className={styles.option} textValue={option.label}>
			<span className={styles.value}>{option.label}</span>
			<CheckIcon />
		</ListBoxItem>
	);
}

/** A single choice from a list too long for radio buttons. */
export function Select<K extends string>({
	label,
	options = [],
	groups,
	onChange,
	description,
	errorMessage,
	...props
}: SelectProps<K>) {
	return (
		<AriaSelect
			{...props}
			// Opens and closes as a transition (./openState).
			{...useOpenState()}
			// Keys come from `options`, so they are of type K.
			onChange={(key) => key !== null && onChange?.(key as K)}
			className={field.field}
		>
			{label && <Label className={field.label}>{label}</Label>}
			<Button className={`${field.box} ${styles.button}`}>
				{/* The option's label only, without its check mark. */}
				<SelectValue className={styles.value}>
					{({ isPlaceholder, selectedText, defaultChildren }) =>
						isPlaceholder ? defaultChildren : selectedText
					}
				</SelectValue>
				<ChevronDownIcon />
			</Button>
			{description && (
				<Text slot="description" className={field.description}>
					{description}
				</Text>
			)}
			<FieldError className={field.error}>{errorMessage}</FieldError>
			<Popover className={`${overlay.popover} ${styles.popover}`}>
				{groups ? (
					<ListBox className={styles.list} items={groups}>
						{(group) => (
							<ListBoxSection className={styles.section}>
								{group.label && (
									<Header className={styles.header}>{group.label}</Header>
								)}
								<Collection items={group.options}>{item}</Collection>
							</ListBoxSection>
						)}
					</ListBox>
				) : (
					<ListBox className={styles.list} items={options}>
						{item}
					</ListBox>
				)}
			</Popover>
		</AriaSelect>
	);
}
