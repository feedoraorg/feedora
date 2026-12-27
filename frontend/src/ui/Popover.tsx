// SPDX-License-Identifier: AGPL-3.0-only

import type { ReactNode, RefObject } from "react";
import {
	Dialog as AriaDialog,
	Popover as AriaPopover,
	type PopoverProps as AriaPopoverProps,
} from "react-aria-components";
import styles from "./Popover.module.css";

export type PopoverProps = Pick<
	AriaPopoverProps,
	"placement" | "isOpen" | "onOpenChange"
> & {
	/** The accessible name of the popover. */
	label: string;
	/** What it floats next to, outside a DialogTrigger (with `isOpen`). */
	triggerRef?: RefObject<Element | null>;
	children: ReactNode | ((close: () => void) => ReactNode);
};

/** Content that floats next to the Button or IconButton before it in a
    DialogTrigger (from ./Dialog), or next to `triggerRef`. Escape and a click
    outside close it. */
export function Popover({
	label,
	children,
	placement,
	isOpen,
	onOpenChange,
	triggerRef,
}: PopoverProps) {
	return (
		<AriaPopover
			className={`${styles.popover} ${styles.content}`}
			placement={placement}
			isOpen={isOpen}
			onOpenChange={onOpenChange}
			triggerRef={triggerRef}
		>
			<AriaDialog aria-label={label} className={styles.dialog}>
				{({ close }) =>
					typeof children === "function"
						? // Outside a DialogTrigger, its dialog's close has no state.
							children(triggerRef ? () => onOpenChange?.(false) : close)
						: children
				}
			</AriaDialog>
		</AriaPopover>
	);
}
