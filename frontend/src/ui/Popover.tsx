import type { ReactNode } from "react";
import {
	Dialog as AriaDialog,
	Popover as AriaPopover,
	type PopoverProps as AriaPopoverProps,
} from "react-aria-components";
import styles from "./Popover.module.css";

export type PopoverProps = Pick<AriaPopoverProps, "placement"> & {
	/** The accessible name of the popover. */
	label: string;
	children: ReactNode;
};

/** Content that floats next to the Button or IconButton before it in a
    DialogTrigger (from ./Dialog). Escape and a click outside close it. */
export function Popover({ label, children, placement }: PopoverProps) {
	return (
		<AriaPopover
			className={`${styles.popover} ${styles.content}`}
			placement={placement}
		>
			<AriaDialog aria-label={label} className={styles.dialog}>
				{children}
			</AriaDialog>
		</AriaPopover>
	);
}
