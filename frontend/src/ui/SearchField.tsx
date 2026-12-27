// SPDX-License-Identifier: AGPL-3.0-only

import {
	SearchField as AriaSearchField,
	type SearchFieldProps as AriaSearchFieldProps,
	Input,
} from "react-aria-components";
import { t } from "../lib/i18n";
import field from "./Field.module.css";
import { IconButton } from "./IconButton";
import { SearchIcon, XIcon } from "./icons/icons";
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

/** A search box. Enter submits it; Escape, and the × button shown while it
    holds text, clear it and keep the focus in it. */
export function SearchField({
	label,
	placeholder,
	...props
}: SearchFieldProps) {
	return (
		<AriaSearchField {...props} aria-label={label} className={styles.field}>
			{({ isEmpty }) => (
				<>
					<SearchIcon />
					<Input
						className={`${field.box} ${text.input} ${styles.input}`}
						placeholder={placeholder}
					/>
					{/* The field makes this its clear button: out of the Tab
					    order (Escape clears from the keyboard), and a press
					    keeps the focus, and a phone's keyboard, in the box. */}
					{!isEmpty && (
						<IconButton label={t("search.clear")} icon={<XIcon />} />
					)}
				</>
			)}
		</AriaSearchField>
	);
}
