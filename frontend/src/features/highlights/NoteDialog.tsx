// SPDX-License-Identifier: AGPL-3.0-only

import { useEffect, useRef, useState } from "react";
import { Form, useLocale } from "react-aria-components";
import { useBackWhileOpen } from "../../app/router";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Dialog } from "../../ui/Dialog";
import { Popover } from "../../ui/Popover";
import { TextField } from "../../ui/TextField";
import { showToast } from "../../ui/toasts";
import styles from "./Highlights.module.css";

// As the server keeps it (highlights/routes.py), in Unicode code points: an
// emoji counts once, where the browser's maxlength counts it twice or more.
const MAX_NOTE = 2000;

/** A note that couldn't be saved, and why. */
export type Unsaved = { text: string; failure: string };

export type NoteDialogProps = {
	/** The highlighted text, shown above the note. */
	quote: string;
	note: string | null;
	/** What was written when the box closed on a save that then failed. */
	unsaved?: Unsaved;
	/** Where the highlight shows: a popover beside it there, else (a touch
	    screen) a dialog. */
	anchor: DOMRect | null;
	onOpenChange: (isOpen: boolean) => void;
	/** Saves the note as written; an empty one removes it. Resolves to null
	    once saved, else to why it wasn't. */
	onSave: (note: string) => Promise<string | null>;
	/** Opens the box again on a note whose save failed after it was closed
	    without Cancel; false when it can't. */
	onUnsaved: (unsaved: Unsaved) => boolean;
};

/** A highlight's note: a box with Save, which closes once the note is saved
    (product §5, Highlights). */
export function NoteDialog({
	quote,
	note,
	unsaved,
	anchor,
	onOpenChange,
	onSave,
	onUnsaved,
}: NoteDialogProps) {
	const [text, setText] = useState(unsaved?.text ?? note ?? "");
	const [isSaving, setSaving] = useState(false);
	const [failure, setFailure] = useState(unsaved?.failure ?? null);
	const { locale } = useLocale();
	const length = [...text].length;
	const isOpen = useRef(true);
	const isCancelled = useRef(false);
	useEffect(() => {
		isOpen.current = true;
		return () => {
			isOpen.current = false;
		};
	}, []);
	const save = async (close: () => void) => {
		// Closed unchanged, unless an earlier Save failed.
		if (failure === null && text === (note ?? "")) return close();
		setSaving(true);
		setFailure(null);
		const failed = await onSave(text);
		// Closed meanwhile: it opens again, so that the text isn't lost. After
		// Cancel, or once the article is left, a toast says it.
		if (!isOpen.current) {
			if (
				failed &&
				!isCancelled.current &&
				onUnsaved({ text, failure: failed })
			)
				return;
			// The reason only: the note as it is now can be long.
			if (failed) showToast(failed.split("\n")[0] ?? failed);
			return;
		}
		setSaving(false);
		if (failed) setFailure(failed);
		else close();
	};
	const at = useRef<HTMLSpanElement>(null);
	// Back closes the popover, as it does a dialog (ui/Dialog).
	useBackWhileOpen(anchor !== null, () => onOpenChange(false));
	const form = (close: () => void) => (
		<Form
			className={styles.noteForm}
			onSubmit={(event) => {
				event.preventDefault();
				if (!isSaving) void save(close);
			}}
		>
			<blockquote className={styles.quote}>{quote}</blockquote>
			<TextField
				label={t("highlights.note")}
				isMultiline
				autoFocus
				isReadOnly={isSaving}
				isInvalid={length > MAX_NOTE}
				errorMessage={t("highlights.noteTooLong", {
					count: new Intl.NumberFormat(locale).format(length),
					max: new Intl.NumberFormat(locale).format(MAX_NOTE),
				})}
				value={text}
				onChange={setText}
			/>
			{failure && (
				<p role="alert" className={styles.noteFailure}>
					{failure}
				</p>
			)}
			<div className={styles.noteActions}>
				<Button
					variant="secondary"
					onPress={() => {
						isCancelled.current = true;
						close();
					}}
				>
					{t("dialog.cancel")}
				</Button>
				<Button type="submit" variant="primary" isPending={isSaving}>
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
