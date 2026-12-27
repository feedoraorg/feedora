// SPDX-License-Identifier: AGPL-3.0-only

import type { ReactNode } from "react";
import {
	Menu as AriaMenu,
	MenuItem as AriaMenuItem,
	type MenuItemProps as AriaMenuItemProps,
	type MenuProps as AriaMenuProps,
	MenuTrigger as AriaMenuTrigger,
	type MenuTriggerProps,
	Popover,
	Separator,
} from "react-aria-components";
import { CheckIcon } from "./icons/icons";
import styles from "./Menu.module.css";
import { useOpenState } from "./openState";
import overlay from "./Popover.module.css";

/** Opens and closes its Menu as a transition (./openState). */
export function MenuTrigger({
	onOpenChange,
	...props
}: Omit<MenuTriggerProps, "isOpen" | "defaultOpen">) {
	return <AriaMenuTrigger {...props} {...useOpenState(onOpenChange)} />;
}

export type MenuProps<T> = Omit<AriaMenuProps<T>, "className" | "style">;

/** A menu of actions, opened by the Button or IconButton before it in a
    MenuTrigger. */
export function Menu<T extends object>({
	placement = "bottom end",
	...props
}: MenuProps<T> & { placement?: "bottom start" | "bottom end" }) {
	return (
		<Popover className={overlay.popover} placement={placement}>
			<AriaMenu {...props} className={styles.menu} />
		</Popover>
	);
}

export type MenuItemProps<T> = Omit<
	AriaMenuItemProps<T>,
	"className" | "style"
>;

export function MenuItem<T extends object>(props: MenuItemProps<T>) {
	return <AriaMenuItem {...props} className={styles.item} />;
}

export function MenuSeparator() {
	return <Separator className={styles.separator} />;
}

/** An item of a menu with `selectionMode`, checked while selected. */
export function CheckMenuItem<T extends object>({
	children,
	...props
}: Omit<MenuItemProps<T>, "children"> & { children: ReactNode }) {
	return (
		<AriaMenuItem {...props} className={styles.item}>
			{({ isSelected }) => (
				<>
					<span className={styles.check}>{isSelected && <CheckIcon />}</span>
					{children}
				</>
			)}
		</AriaMenuItem>
	);
}

/** Runs `then` once the closing menu has given the focus back to its
    button, or after a few frames at most: a dialog opened from the menu then
    gives the focus back to that button too. */
export function afterFocusOn(
	button: HTMLElement | null,
	then: () => void,
	frames = 10,
) {
	if (!button || document.activeElement === button) then();
	else if (frames === 0) {
		button.focus();
		then();
	} else requestAnimationFrame(() => afterFocusOn(button, then, frames - 1));
}
