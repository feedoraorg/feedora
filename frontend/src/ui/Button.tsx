import {
	Button as AriaButton,
	type ButtonProps as AriaButtonProps,
} from "react-aria-components";
import styles from "./Button.module.css";

export type ButtonProps = Omit<AriaButtonProps, "className" | "style"> & {
	/** Primary for the main action of a view or dialog, danger for deletions,
	    quiet for an action among a navigation list's rows. */
	variant?: "primary" | "secondary" | "danger" | "quiet";
};

export function Button({ variant = "secondary", ...props }: ButtonProps) {
	return (
		<AriaButton {...props} className={`${styles.button} ${styles[variant]}`} />
	);
}
