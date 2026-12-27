// SPDX-License-Identifier: AGPL-3.0-only

import { useRef, useState } from "react";
import {
	ComboBox as AriaComboBox,
	Button,
	ComboBoxContext,
	FieldError,
	Input,
	Label,
	ListBox,
	ListBoxItem,
	ListLayout,
	Popover,
	Text,
	useSlottedContext,
	Virtualizer,
} from "react-aria-components";
import { isComposingPress } from "../lib/keys";
import styles from "./ComboBox.module.css";
import field from "./Field.module.css";
import { ChevronDownIcon, XIcon } from "./icons/icons";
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
	/** The name of a button that empties the box, shown while it holds text. */
	clearLabel?: string;
};

// The height of a row before it is measured: rows are taller on touch
// screens (Select.module.css).
const LAYOUT = { estimatedRowHeight: 34 };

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
	clearLabel,
}: ComboBoxProps) {
	const input = useRef<HTMLInputElement>(null);
	const [picked, setPicked] = useState<string | null>(null);
	// Disabled by a part around it (ControlsDisabled.tsx).
	const isDisabled = !!useSlottedContext(ComboBoxContext)?.isDisabled;
	const canClear = clearLabel !== undefined && value !== "" && !isDisabled;
	return (
		<AriaComboBox
			// Opens and closes as a transition (./openState).
			{...useOpenState()}
			allowsCustomValue
			menuTrigger="focus"
			items={options}
			inputValue={value}
			onInputChange={(text) => {
				// Typing forgets the pick, even back to its name.
				if (text !== picked) setPicked(null);
				onChange(text);
			}}
			// The choice just picked, while the text is still its name: the
			// text then changes with the pick, which doesn't read as typing
			// that opens the list again.
			selectedKey={picked !== null && picked === value ? picked : null}
			onSelectionChange={(key) => {
				if (key === null) return;
				setPicked(String(key));
				onChange(String(key));
				onCommit(String(key));
			}}
			isInvalid={isInvalid}
			className={field.field}
		>
			<Label className={field.label}>{label}</Label>
			<div className={styles.box}>
				<Input
					ref={input}
					className={`${field.box} ${text.input} ${styles.input}`}
					data-clearable={canClear || undefined}
					onBlur={() => onCommit(value)}
					onKeyDown={(event) => {
						// Enter on a focused suggestion picks it instead: committing
						// the text as typed as well would save it over the pick.
						const isOnSuggestion = event.currentTarget.hasAttribute(
							"aria-activedescendant",
						);
						if (
							event.key === "Enter" &&
							!isOnSuggestion &&
							!isComposingPress(event.nativeEvent)
						) {
							onCommit(value);
						}
					}}
					autoComplete="off"
					spellCheck="false"
				/>
				{canClear && (
					<Button
						// Not the button that opens the list.
						slot={null}
						// The box keeps the focus, so leaving it commits nothing; as
						// the list's button, it is no Tab stop.
						preventFocusOnPress
						excludeFromTabOrder
						aria-label={clearLabel}
						className={`${styles.button} ${styles.clear}`}
						onPress={() => {
							onChange("");
							input.current?.focus();
						}}
					>
						<XIcon />
					</Button>
				)}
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
			<Popover
				className={`${overlay.popover} ${select.popover} ${styles.popover}`}
			>
				{/* Only the rows in view are rendered: a provider can list
				    hundreds of models. */}
				<Virtualizer layout={ListLayout} layoutOptions={LAYOUT}>
					<ListBox className={`${select.list} ${styles.list}`}>
						{(option: Option<string>) => (
							<ListBoxItem className={select.option} textValue={option.label}>
								<span className={select.value}>{option.label}</span>
							</ListBoxItem>
						)}
					</ListBox>
				</Virtualizer>
			</Popover>
		</AriaComboBox>
	);
}
