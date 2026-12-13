import { useState } from "react";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Dialog, DialogActions } from "../../ui/Dialog";
import { TextField } from "../../ui/TextField";
import styles from "./Highlights.module.css";

// As the server keeps it (highlights/routes.py).
export const MAX_NOTE = 2000;

export type NoteDialogProps = {
	/** The highlighted text, shown above the note. */
	quote: string;
	note: string | null;
	isOpen: boolean;
	onOpenChange: (isOpen: boolean) => void;
	/** Called with the note as written; an empty one removes it. */
	onSave: (note: string) => void;
};

/** A highlight's note: a box with Save (product §5, Highlights). */
export function NoteDialog({
	quote,
	note,
	isOpen,
	onOpenChange,
	onSave,
}: NoteDialogProps) {
	const [text, setText] = useState(note ?? "");
	return (
		<Dialog
			title={t("highlights.note")}
			isOpen={isOpen}
			onOpenChange={onOpenChange}
		>
			{(close) => (
				<form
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
					<DialogActions>
						<Button variant="secondary" onPress={close}>
							{t("dialog.cancel")}
						</Button>
						<Button type="submit" variant="primary">
							{t("dialog.save")}
						</Button>
					</DialogActions>
				</form>
			)}
		</Dialog>
	);
}
