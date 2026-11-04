import type { ReactNode } from "react";
import {
	Button as AriaButton,
	type ButtonProps as AriaButtonProps,
	Link as AriaLink,
	ToggleButton as AriaToggleButton,
	type ToggleButtonProps as AriaToggleButtonProps,
	Tooltip,
	TooltipTrigger,
} from "react-aria-components";
import styles from "./IconButton.module.css";

type IconProps = {
	/** The control's accessible name, also shown as its tooltip. */
	label: string;
	icon: ReactNode;
};

function WithTooltip({
	label,
	children,
}: {
	label: string;
	children: ReactNode;
}) {
	return (
		<TooltipTrigger delay={600}>
			{children}
			<Tooltip className={styles.tooltip} offset={6}>
				{label}
			</Tooltip>
		</TooltipTrigger>
	);
}

export type IconButtonProps = Omit<
	AriaButtonProps,
	"className" | "style" | "children" | "aria-label"
> &
	IconProps;

/** A button showing only an icon. Its label is the tooltip on hover and
    keyboard focus; touch screens show no tooltips. */
export function IconButton({ label, icon, ...props }: IconButtonProps) {
	return (
		<WithTooltip label={label}>
			<AriaButton {...props} aria-label={label} className={styles.button}>
				{icon}
			</AriaButton>
		</WithTooltip>
	);
}

export type IconToggleProps = Omit<
	AriaToggleButtonProps,
	"className" | "style" | "children" | "aria-label"
> &
	IconProps;

/** An icon button that stays pressed while its state is on, such as Star:
    its label names the state, and assistive technology reads it as pressed
    or not. The icon fills while pressed. */
export function IconToggle({ label, icon, ...props }: IconToggleProps) {
	return (
		<WithTooltip label={label}>
			<AriaToggleButton {...props} aria-label={label} className={styles.button}>
				{icon}
			</AriaToggleButton>
		</WithTooltip>
	);
}

export type IconLinkProps = IconProps & {
	/** A page outside Feedora, opened in a new tab without referrer. */
	href: string;
};

/** A link to another site that looks like an icon button. */
export function IconLink({ label, icon, href }: IconLinkProps) {
	return (
		<WithTooltip label={label}>
			<AriaLink
				href={href}
				target="_blank"
				rel="noopener noreferrer"
				aria-label={label}
				className={styles.button}
			>
				{icon}
			</AriaLink>
		</WithTooltip>
	);
}
