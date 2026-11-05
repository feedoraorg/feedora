import type { ReactNode } from "react";
import {
	Button as AriaButton,
	type ButtonProps as AriaButtonProps,
	Link as AriaLink,
} from "react-aria-components";
import styles from "./Button.module.css";

type Variant = "primary" | "secondary" | "danger" | "quiet";

export type ButtonProps = Omit<AriaButtonProps, "className" | "style"> & {
	/** Primary for the main action of a view or dialog, danger for deletions,
	    quiet for an action among a navigation list's rows. */
	variant?: Variant;
};

export function Button({ variant = "secondary", ...props }: ButtonProps) {
	return (
		<AriaButton {...props} className={`${styles.button} ${styles[variant]}`} />
	);
}

/** A link that looks like a button and downloads its target, which the
    browser saves as it arrives, outside the app's router. */
export function DownloadButton({
	href,
	variant = "secondary",
	children,
}: {
	href: string;
	variant?: Variant;
	children: ReactNode;
}) {
	return (
		<AriaLink
			href={href}
			download
			className={`${styles.button} ${styles[variant]}`}
		>
			{children}
		</AriaLink>
	);
}
