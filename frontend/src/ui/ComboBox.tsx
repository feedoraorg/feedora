import {
	ComboBox as AriaComboBox,
	Button,
	FieldError,
	Input,
	Label,
	ListBox,
	ListBoxItem,
	Popover,
	Text,
} from "react-aria-components";
import styles from "./ComboBox.module.css";
import field from "./Field.module.css";
import { ChevronDownIcon } from "./icons/icons";
import type { Option } from "./Option";
import { useOpenState } from "./openState";
import overlay from "./Popover.module.css";
import select from "./Select.module.css";
import text from "./TextField.module.css";

export type ComboBoxProps = {
	label: string;
	description?: string;
	errorMessage?: string;
	isInvalid?: boolean;
	/** The choices that match what is typed: the caller filters them. */
	options: readonly Option<string>[];
	/** What is typed, which may be any text, not only a choice. */
	value: string;
	onChange: (value: string) => void;
	/** The text is done: a choice was picked, Enter pressed or the box left. */
	onCommit: (value: string) => void;
};

/** A text box that suggests choices as you type and also takes any text. */
export function ComboBox({
	label,
	description,
	errorMessage,
	options,
	value,
	onChange,
	onCommit,
	isInvalid,
}: ComboBoxProps) {
	return (
		<AriaComboBox
			// Opens and closes as a transition (./openState).
			{...useOpenState()}
			allowsCustomValue
			menuTrigger="focus"
			items={options}
			inputValue={value}
			onInputChange={onChange}
			selectedKey={null}
			onSelectionChange={(key) => {
				if (key === null) return;
				onChange(String(key));
				onCommit(String(key));
			}}
			isInvalid={isInvalid}
			className={field.field}
		>
			<Label className={field.label}>{label}</Label>
			<div className={styles.box}>
				<Input
					className={`${field.box} ${text.input} ${styles.input}`}
					onBlur={() => onCommit(value)}
					onKeyDown={(event) => {
						// Enter on a focused suggestion picks it instead: committing
						// the text as typed as well would save it over the pick.
						const isOnSuggestion = event.currentTarget.hasAttribute(
							"aria-activedescendant",
						);
						if (event.key === "Enter" && !isOnSuggestion) onCommit(value);
					}}
					autoComplete="off"
					spellCheck="false"
				/>
				<Button className={styles.button}>
					<ChevronDownIcon />
				</Button>
			</div>
			{description && (
				<Text slot="description" className={field.description}>
					{description}
				</Text>
			)}
			<FieldError className={field.error}>{errorMessage}</FieldError>
			<Popover className={`${overlay.popover} ${select.popover}`}>
				<ListBox className={select.list}>
					{(option: Option<string>) => (
						<ListBoxItem className={select.option} textValue={option.label}>
							<span className={select.value}>{option.label}</span>
						</ListBoxItem>
					)}
				</ListBox>
			</Popover>
		</AriaComboBox>
	);
}
