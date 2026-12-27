// SPDX-License-Identifier: AGPL-3.0-only

import type { ReactNode, Ref } from "react";
import {
	TextField as AriaTextField,
	type TextFieldProps as AriaTextFieldProps,
	FieldError,
	Input,
	Label,
	Text,
	TextArea,
} from "react-aria-components";
import field from "./Field.module.css";
import styles from "./TextField.module.css";

export type TextFieldProps = Omit<
	AriaTextFieldProps,
	"className" | "style" | "children"
> & {
	label: string;
	/** Text, which can hold a link. */
	description?: ReactNode;
	/** Read out by screen readers as it changes, such as a name found for
	    what is typed. */
	isDescriptionLive?: boolean;
	/** Shown while the field is invalid, either from `isInvalid` or from its
	    validation; without it the browser's own message is shown. */
	errorMessage?: string;
	placeholder?: string;
	/** Several lines, such as instructions or JSON. */
	isMultiline?: boolean;
	/** The text box itself, to focus it again. */
	boxRef?: Ref<HTMLInputElement & HTMLTextAreaElement>;
};

export function TextField({
	label,
	description,
	isDescriptionLive = false,
	errorMessage,
	placeholder,
	isMultiline = false,
	boxRef,
	...props
}: TextFieldProps) {
	const Box = isMultiline ? TextArea : Input;
	return (
		<AriaTextField {...props} className={field.field}>
			<Label className={field.label}>{label}</Label>
			<Box
				ref={boxRef}
				className={`${field.box} ${styles.input}${isMultiline ? ` ${styles.multiline}` : ""}`}
				placeholder={placeholder}
			/>
			{description && (
				<Text
					slot="description"
					className={field.description}
					aria-live={isDescriptionLive ? "polite" : undefined}
				>
					{description}
				</Text>
			)}
			<FieldError className={field.error}>{errorMessage}</FieldError>
		</AriaTextField>
	);
}
