import { startTransition, useState } from "react";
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
import styles from "./Menu.module.css";
import overlay from "./Popover.module.css";

/** Opens and closes its Menu as a transition, so that the pressed button
    paints before the menu renders (architecture §14, INP). */
export function MenuTrigger(
	props: Omit<MenuTriggerProps, "isOpen" | "defaultOpen" | "onOpenChange">,
) {
	const [isOpen, setOpen] = useState(false);
	return (
		<AriaMenuTrigger
			{...props}
			isOpen={isOpen}
			onOpenChange={(open) => startTransition(() => setOpen(open))}
		/>
	);
}

export type MenuProps<T> = Omit<AriaMenuProps<T>, "className" | "style">;

/** A menu of actions, opened by the Button or IconButton before it in a
    MenuTrigger. */
export function Menu<T extends object>(props: MenuProps<T>) {
	return (
		<Popover className={overlay.popover} placement="bottom end">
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
