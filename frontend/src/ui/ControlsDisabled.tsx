// SPDX-License-Identifier: AGPL-3.0-only

import type { ReactNode } from "react";
import {
	ButtonContext,
	CheckboxContext,
	ComboBoxContext,
	Provider,
	RadioGroupContext,
	SearchFieldContext,
	SelectContext,
	SliderContext,
	SwitchContext,
	TextFieldContext,
	ToggleButtonContext,
	ToggleButtonGroupContext,
} from "react-aria-components";
import { DownloadsDisabled } from "./Button";

/** Greys out every control inside, whatever its own state, or with
    `value={false}` gives those inside a disabled part their own state back.
    Links stay, except downloads; so do the buttons that open a disclosure. */
export function ControlsDisabled({
	value,
	children,
}: {
	value: boolean;
	children: ReactNode;
}) {
	const state = value ? DISABLED : OWN;
	return (
		<Provider
			values={[
				[ButtonContext, state],
				[CheckboxContext, state],
				[ComboBoxContext, state],
				[RadioGroupContext, state],
				[SearchFieldContext, state],
				[SelectContext, state],
				[SliderContext, state],
				[SwitchContext, state],
				[TextFieldContext, state],
				[ToggleButtonContext, state],
				[ToggleButtonGroupContext, state],
			]}
		>
			<DownloadsDisabled value={value}>{children}</DownloadsDisabled>
		</Provider>
	);
}

const DISABLED = { isDisabled: true };
const OWN = {};
