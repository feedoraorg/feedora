import { type ReactNode, useDeferredValue } from "react";
import {
	Dialog as AriaDialog,
	Modal,
	ModalOverlay,
} from "react-aria-components";
import styles from "./Drawer.module.css";

export type DrawerProps = {
	/** The drawer's accessible name. */
	label: string;
	isOpen: boolean;
	onOpenChange: (isOpen: boolean) => void;
	/** The edge it slides in from: the start, as a menu, or the end, as a
	    wider panel beside the content, the whole screen on a phone. */
	side?: "start" | "end";
	children: ReactNode;
};

/** A panel that slides in over the page from one edge. Escape or a click
    outside closes it; focus stays inside and returns to the trigger. */
export function Drawer({
	label,
	children,
	isOpen,
	onOpenChange,
	side = "start",
}: DrawerProps) {
	return (
		<ModalOverlay
			// Opens and closes as a transition (./openState).
			isOpen={useDeferredValue(isOpen)}
			onOpenChange={onOpenChange}
			isDismissable
			className={styles.overlay}
		>
			<Modal className={styles.drawer} data-side={side}>
				<AriaDialog aria-label={label} className={styles.dialog}>
					{children}
				</AriaDialog>
			</Modal>
		</ModalOverlay>
	);
}
