import {
	TextField as AriaTextField,
	type TextFieldProps as AriaTextFieldProps,
	FieldError,
	Input,
	Label,
	Text,
} from "react-aria-components";
import field from "./Field.module.css";
import styles from "./TextField.module.css";

export type TextFieldProps = Omit<
	AriaTextFieldProps,
	"className" | "style" | "children"
> & {
	label: string;
	description?: string;
	/** Shown while the field is invalid, either from `isInvalid` or from its
	    validation; without it the browser's own message is shown. */
	errorMessage?: string;
	placeholder?: string;
};

export function TextField({
	label,
	description,
	errorMessage,
	placeholder,
	...props
}: TextFieldProps) {
	return (
		<AriaTextField {...props} className={field.field}>
			<Label className={field.label}>{label}</Label>
			<Input
				className={`${field.box} ${styles.input}`}
				placeholder={placeholder}
			/>
			{description && (
				<Text slot="description" className={field.description}>
					{description}
				</Text>
			)}
			<FieldError className={field.error}>{errorMessage}</FieldError>
		</AriaTextField>
	);
}
