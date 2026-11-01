import {
	Button as AriaButton,
	type ButtonProps as AriaButtonProps,
} from "react-aria-components";
import styles from "./Button.module.css";

export type ButtonProps = Omit<AriaButtonProps, "className" | "style"> & {
	/** Primary for the main action of a view or dialog, danger for deletions. */
	variant?: "primary" | "secondary" | "danger";
};

export function Button({ variant = "secondary", ...props }: ButtonProps) {
	return (
		<AriaButton {...props} className={`${styles.button} ${styles[variant]}`} />
	);
}
