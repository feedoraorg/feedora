import { type ReactNode, useDeferredValue, useRef } from "react";
import {
	Dialog as AriaDialog,
	DialogTrigger as AriaDialogTrigger,
	type DialogTriggerProps,
	Heading,
	Modal,
	ModalOverlay,
} from "react-aria-components";
import { useBackWhileOpen } from "../app/router";
import styles from "./Dialog.module.css";
import { useOpenState } from "./openState";
import { ReturnFocus } from "./ReturnFocus";

/** Opens and closes its Dialog or Popover as a transition (./openState).
    Back closes it. */
export function DialogTrigger({
	onOpenChange,
	...props
}: Omit<DialogTriggerProps, "isOpen" | "defaultOpen">) {
	const state = useOpenState(onOpenChange);
	useBackWhileOpen(state.isOpen, () => state.onOpenChange(false));
	return <AriaDialogTrigger {...props} {...state} />;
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
	/** One size whatever it shows, for a flow of several steps: its
	    DialogBody scrolls between what stays above it and the actions. */
	isSteady?: boolean;
	/** The element that says what an alert dialog asks. */
	"aria-describedby"?: string;
};

/** A modal dialog. Escape and Back close it, and so does a click outside
    unless it is an alert dialog. Focus stays inside and returns to the
    trigger as it starts to close. */
export function Dialog({
	title,
	children,
	role = "dialog",
	isWide = false,
	isSteady = false,
	"aria-describedby": describedBy,
	isOpen,
	onOpenChange,
}: DialogProps) {
	// Inside a DialogTrigger, the trigger's state has its entry.
	useBackWhileOpen(isOpen === true, () => onOpenChange?.(false));
	const modal = useRef<HTMLDivElement>(null);
	return (
		<ModalOverlay
			// Opens and closes as a transition (./openState).
			isOpen={useDeferredValue(isOpen)}
			onOpenChange={onOpenChange}
			isDismissable={role === "dialog"}
			className={styles.overlay}
		>
			<Modal
				ref={modal}
				className={[
					styles.modal,
					isWide && styles.wide,
					isSteady && styles.steady,
				]
					.filter(Boolean)
					.join(" ")}
			>
				{({ isExiting }) => (
					<ReturnFocus overlay={modal} isExiting={isExiting}>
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
					</ReturnFocus>
				)}
			</Modal>
		</ModalOverlay>
	);
}

/** The row of buttons at the end of a dialog, the main action last. */
export function DialogActions({ children }: { children: ReactNode }) {
	return <div className={styles.actions}>{children}</div>;
}

/** What a dialog shows between its head and its actions. In a steady
    dialog it takes the room left and scrolls; anywhere else it is as tall
    as what it holds. */
export function DialogBody({ children }: { children: ReactNode }) {
	return <div className={styles.body}>{children}</div>;
}
