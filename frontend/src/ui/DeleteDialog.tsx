import { useId } from "react";
import { t } from "../lib/i18n";
import { Button } from "./Button";
import { Dialog, DialogActions } from "./Dialog";

/** Asks before a deletion, open as long as it is rendered. Cancel waits for
    a deletion under way. */
export function DeleteDialog({
	title,
	help,
	action,
	isPending,
	onDelete,
	onClose,
}: {
	title: string;
	/** What goes with it. */
	help: string;
	/** The danger button's label. */
	action: string;
	isPending: boolean;
	onDelete: () => void;
	onClose: () => void;
}) {
	const id = useId();
	return (
		<Dialog
			title={title}
			role="alertdialog"
			aria-describedby={id}
			isOpen
			onOpenChange={(isOpen) => isOpen || onClose()}
		>
			{(close) => (
				<>
					<p id={id}>{help}</p>
					<DialogActions>
						<Button onPress={close} isDisabled={isPending}>
							{t("dialog.cancel")}
						</Button>
						<Button variant="danger" onPress={onDelete} isPending={isPending}>
							{action}
						</Button>
					</DialogActions>
				</>
			)}
		</Dialog>
	);
}
