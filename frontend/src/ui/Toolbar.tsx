// SPDX-License-Identifier: AGPL-3.0-only

import type { ReactNode } from "react";
import { Toolbar as AriaToolbar } from "react-aria-components";

export type ToolbarProps = {
	label: string;
	children: ReactNode;
	/** The caller's layout of its controls. */
	className?: string;
};

/** A row of controls that is one Tab stop: the arrow keys move between
    them. */
export function Toolbar({ label, children, className }: ToolbarProps) {
	return (
		<AriaToolbar aria-label={label} className={className}>
			{children}
		</AriaToolbar>
	);
}
