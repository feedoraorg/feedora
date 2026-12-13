import { useRef, useState } from "react";
import { Form } from "react-aria-components";
import { useBackWhileOpen } from "../../app/router";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Dialog } from "../../ui/Dialog";
import { Popover } from "../../ui/Popover";
import { TextField } from "../../ui/TextField";
import styles from "./Highlights.module.css";

// As the server keeps it (highlights/routes.py).
export const MAX_NOTE = 2000;

export type NoteDialogProps = {
	/** The highlighted text, shown above the note. */
	quote: string;
	note: string | null;
	/** Where the highlight shows: a popover beside it there, else (a touch
	    screen) a dialog. */
	anchor: DOMRect | null;
	onOpenChange: (isOpen: boolean) => void;
	/** Called with the note as written; an empty one removes it. */
	onSave: (note: string) => void;
};

/** A highlight's note: a box with Save (product §5, Highlights). */
export function NoteDialog({
	quote,
	note,
	anchor,
	onOpenChange,
	onSave,
}: NoteDialogProps) {
	const [text, setText] = useState(note ?? "");
	const at = useRef<HTMLSpanElement>(null);
	// Back closes the popover, as it does a dialog (ui/Dialog).
	useBackWhileOpen(anchor !== null, () => onOpenChange(false));
	const form = (close: () => void) => (
		<Form
			className={styles.noteForm}
			onSubmit={(event) => {
				event.preventDefault();
				onSave(text);
				close();
			}}
		>
			<blockquote className={styles.quote}>{quote}</blockquote>
			<TextField
				label={t("highlights.note")}
				isMultiline
				autoFocus
				maxLength={MAX_NOTE}
				value={text}
				onChange={setText}
			/>
			<div className={styles.noteActions}>
				<Button variant="secondary" onPress={close}>
					{t("dialog.cancel")}
				</Button>
				<Button type="submit" variant="primary">
					{t("dialog.save")}
				</Button>
			</div>
		</Form>
	);
	if (!anchor)
		return (
			<Dialog title={t("highlights.note")} isOpen onOpenChange={onOpenChange}>
				{form}
			</Dialog>
		);
	return (
		<>
			{/* The highlight's place, for the popover to point at. */}
			<span
				ref={at}
				aria-hidden="true"
				className={styles.anchor}
				style={{
					left: anchor.left,
					top: anchor.top,
					width: anchor.width,
					height: anchor.height,
				}}
			/>
			<Popover
				label={t("highlights.note")}
				triggerRef={at}
				placement="bottom"
				isOpen
				onOpenChange={onOpenChange}
			>
				{form}
			</Popover>
		</>
	);
}
