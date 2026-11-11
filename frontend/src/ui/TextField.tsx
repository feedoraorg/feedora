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
	/** Read out by screen readers as it changes, such as a name found for
	    what is typed. */
	isDescriptionLive?: boolean;
	/** Shown while the field is invalid, either from `isInvalid` or from its
	    validation; without it the browser's own message is shown. */
	errorMessage?: string;
	placeholder?: string;
};

export function TextField({
	label,
	description,
	isDescriptionLive = false,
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
