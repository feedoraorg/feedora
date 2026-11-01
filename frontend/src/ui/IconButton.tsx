import type { ReactNode } from "react";
import {
	Button as AriaButton,
	type ButtonProps as AriaButtonProps,
	Tooltip,
	TooltipTrigger,
} from "react-aria-components";
import styles from "./IconButton.module.css";

export type IconButtonProps = Omit<
	AriaButtonProps,
	"className" | "style" | "children" | "aria-label"
> & {
	/** The button's accessible name, also shown as its tooltip. */
	label: string;
	icon: ReactNode;
};

/** A button showing only an icon. Its label is the tooltip on hover and
    keyboard focus; touch screens show no tooltips. */
export function IconButton({ label, icon, ...props }: IconButtonProps) {
	return (
		<TooltipTrigger delay={600}>
			<AriaButton {...props} aria-label={label} className={styles.button}>
				{icon}
			</AriaButton>
			<Tooltip className={styles.tooltip} offset={6}>
				{label}
			</Tooltip>
		</TooltipTrigger>
	);
}
