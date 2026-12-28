// SPDX-License-Identifier: AGPL-3.0-only

import type { ReactNode, Ref } from "react";
import {
	Button as AriaButton,
	type ButtonProps as AriaButtonProps,
	Link as AriaLink,
	ToggleButton as AriaToggleButton,
	type ToggleButtonProps as AriaToggleButtonProps,
	Tooltip,
	TooltipTrigger,
} from "react-aria-components";
import { t } from "../lib/i18n";
import {
	areShortcutsOn,
	type ShortcutId,
	shortcutHint,
} from "../lib/shortcuts";
import styles from "./IconButton.module.css";

type IconProps = {
	/** The control's accessible name, also shown as its tooltip. */
	label: string;
	icon: ReactNode;
	/** The keyboard shortcut doing the same, named in the tooltip. */
	shortcut?: ShortcutId;
};

function WithTooltip({
	label,
	shortcut,
	children,
}: {
	label: string;
	shortcut?: ShortcutId;
	children: ReactNode;
}) {
	return (
		<TooltipTrigger delay={600}>
			{children}
			<Tooltip className={styles.tooltip} offset={6}>
				<TooltipText label={label} shortcut={shortcut} />
			</Tooltip>
		</TooltipTrigger>
	);
}

/** Rendered when the tooltip opens, so it names the key only while it works. */
function TooltipText({
	label,
	shortcut,
}: Pick<IconProps, "label" | "shortcut">) {
	return shortcut && areShortcutsOn()
		? t("keys.hint", { label, key: shortcutHint(shortcut) })
		: label;
}

export type IconButtonProps = Omit<
	AriaButtonProps,
	"className" | "style" | "children" | "aria-label"
> &
	IconProps & {
		/** A shorter tooltip, when the accessible name needs more context
		    than the eye does, such as the article a button in a list acts
		    on. */
		tooltip?: string;
		/** Shown beside the icon when above 0, and read after the label. */
		count?: number;
		ref?: Ref<HTMLButtonElement>;
	};

/** A button showing only an icon. Its label is the tooltip on hover and
    keyboard focus; touch screens show no tooltips. */
export function IconButton({
	label,
	tooltip,
	icon,
	shortcut,
	count = 0,
	...props
}: IconButtonProps) {
	return (
		<WithTooltip label={tooltip ?? label} shortcut={shortcut}>
			<AriaButton
				{...props}
				aria-label={count > 0 ? `${label} ${count}` : label}
				className={styles.button}
			>
				{icon}
				{count > 0 && <span className={styles.count}>{count}</span>}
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
export function IconToggle({
	label,
	icon,
	shortcut,
	...props
}: IconToggleProps) {
	return (
		<WithTooltip label={label} shortcut={shortcut}>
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
export function IconLink({ label, icon, href, shortcut }: IconLinkProps) {
	return (
		<WithTooltip label={label} shortcut={shortcut}>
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
