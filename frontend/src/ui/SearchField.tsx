import {
	SearchField as AriaSearchField,
	type SearchFieldProps as AriaSearchFieldProps,
	Input,
} from "react-aria-components";
import field from "./Field.module.css";
import { SearchIcon } from "./icons/icons";
import styles from "./SearchField.module.css";
import text from "./TextField.module.css";

export type SearchFieldProps = Omit<
	AriaSearchFieldProps,
	"className" | "style" | "children" | "aria-label"
> & {
	/** The accessible name; the search icon stands for it on screen. */
	label: string;
	placeholder?: string;
};

/** A search box. Enter submits it and Escape clears it. */
export function SearchField({
	label,
	placeholder,
	...props
}: SearchFieldProps) {
	return (
		<AriaSearchField {...props} aria-label={label} className={styles.field}>
			<SearchIcon />
			<Input
				className={`${field.box} ${text.input} ${styles.input}`}
				placeholder={placeholder}
			/>
		</AriaSearchField>
	);
}
