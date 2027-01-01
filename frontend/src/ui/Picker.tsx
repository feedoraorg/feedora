// SPDX-License-Identifier: AGPL-3.0-only

import { useState } from "react";
import {
	ComboBox as AriaComboBox,
	Input,
	ListBox,
	ListBoxItem,
	Popover,
} from "react-aria-components";
import { matchKey } from "../lib/names";
import field from "./Field.module.css";
import type { Option } from "./Option";
import overlay from "./Popover.module.css";
import select from "./Select.module.css";
import text from "./TextField.module.css";

export type PickerProps<K extends string> = {
	/** The accessible name; the placeholder says it on screen. */
	label: string;
	"aria-describedby"?: string;
	placeholder?: string;
	options: readonly Option<K>[];
	/** Called with the option picked; the box is then empty again. */
	onPick: (id: K) => void;
};

/** A box that searches `options` as you type and adds the one picked, such as
    a chip to a list. */
export function Picker<K extends string>({
	label,
	placeholder,
	options,
	onPick,
	...props
}: PickerProps<K>) {
	const [input, setInput] = useState("");
	// A pick starts a fresh box, closed and empty, with the focus kept.
	const [picks, setPicks] = useState(0);
	const query = matchKey(input.trim());
	const shown = options.filter((option) =>
		matchKey(option.label).includes(query),
	);
	return (
		<AriaComboBox
			key={picks}
			{...props}
			aria-label={label}
			items={shown}
			inputValue={input}
			onInputChange={setInput}
			selectedKey={null}
			onSelectionChange={(key) => {
				if (key === null) return;
				// Keys come from `options`, so they are of type K.
				onPick(key as K);
				setInput("");
				setPicks((n) => n + 1);
			}}
			className={field.field}
		>
			<Input
				autoFocus={picks > 0}
				className={`${field.box} ${text.input}`}
				placeholder={placeholder}
			/>
			<Popover className={`${overlay.popover} ${select.popover}`}>
				<ListBox className={select.list}>
					{(option: Option<K>) => (
						<ListBoxItem className={select.option} textValue={option.label}>
							<span className={select.value} dir="auto">
								{option.label}
							</span>
						</ListBoxItem>
					)}
				</ListBox>
			</Popover>
		</AriaComboBox>
	);
}
