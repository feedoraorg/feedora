// SPDX-License-Identifier: AGPL-3.0-only

import type { ReactNode, Ref } from "react";
import { Toolbar as AriaToolbar } from "react-aria-components";
import styles from "./Bar.module.css";

export type BarProps = {
	children?: ReactNode;
	/** Names the bar as a toolbar: one Tab stop, the arrow keys moving
	    between its controls. Without it the bar is a header. */
	label?: string;
	/** `top` stays at the top of its pane; `bottom` spreads its buttons
	    across the phone's bottom bar. */
	edge?: "top" | "bottom";
	/** The caller's layout of what the bar holds, never of the bar. */
	className?: string;
	ref?: Ref<HTMLElement>;
	"data-back"?: string;
};

/** A bar of the app: a pane's header, the reader's top bar or the phone's
    bottom bar. Every bar has the same height and edges, its leading control
    first and ⋯ last (product.md › Bars). */
export function Bar({
	children,
	label,
	edge = "top",
	className,
	ref,
	...data
}: BarProps) {
	const classes = `${styles.bar} ${styles[edge]} ${className ?? ""}`;
	return label ? (
		<AriaToolbar
			ref={ref as Ref<HTMLDivElement>}
			aria-label={label}
			className={classes}
			{...data}
		>
			{children}
		</AriaToolbar>
	) : (
		<header ref={ref} className={classes} {...data}>
			{children}
		</header>
	);
}
