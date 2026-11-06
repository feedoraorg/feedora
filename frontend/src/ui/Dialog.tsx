import { type ReactNode, useDeferredValue } from "react";
import {
	Dialog as AriaDialog,
	DialogTrigger as AriaDialogTrigger,
	type DialogTriggerProps,
	Heading,
	Modal,
	ModalOverlay,
} from "react-aria-components";
import styles from "./Dialog.module.css";
import { useOpenState } from "./openState";

/** Opens and closes its Dialog or Popover as a transition (./openState). */
export function DialogTrigger({
	onOpenChange,
	...props
}: Omit<DialogTriggerProps, "isOpen" | "defaultOpen">) {
	return <AriaDialogTrigger {...props} {...useOpenState(onOpenChange)} />;
}

export type DialogProps = {
	title: string;
	/** The content, or a function of `close` for buttons that close the dialog. */
	children: ReactNode | ((close: () => void) => ReactNode);
	/** `alertdialog` for confirmations, which a click outside doesn't close. */
	role?: "dialog" | "alertdialog";
	/** Controlled state; inside a DialogTrigger these come from the trigger. */
	isOpen?: boolean;
	onOpenChange?: (isOpen: boolean) => void;
	/** Room for two columns, such as the keyboard shortcuts. */
	isWide?: boolean;
	/** The element that says what an alert dialog asks. */
	"aria-describedby"?: string;
};

/** A modal dialog. Escape closes it, and so does a click outside unless it is
    an alert dialog. Focus stays inside and returns to the trigger. */
export function Dialog({
	title,
	children,
	role = "dialog",
	isWide = false,
	"aria-describedby": describedBy,
	isOpen,
	onOpenChange,
}: DialogProps) {
	return (
		<ModalOverlay
			// Opens and closes as a transition (./openState).
			isOpen={useDeferredValue(isOpen)}
			onOpenChange={onOpenChange}
			isDismissable={role === "dialog"}
			className={styles.overlay}
		>
			<Modal
				className={isWide ? `${styles.modal} ${styles.wide}` : styles.modal}
			>
				<AriaDialog
					role={role}
					aria-describedby={describedBy}
					className={styles.dialog}
				>
					{({ close }) => (
						<>
							<Heading slot="title" className={styles.title}>
								{title}
							</Heading>
							{typeof children === "function" ? children(close) : children}
						</>
					)}
				</AriaDialog>
			</Modal>
		</ModalOverlay>
	);
}

/** The row of buttons at the end of a dialog, the main action last. */
export function DialogActions({ children }: { children: ReactNode }) {
	return <div className={styles.actions}>{children}</div>;
}
