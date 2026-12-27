// SPDX-License-Identifier: AGPL-3.0-only

import type { ReactNode } from "react";
import { useLocale } from "react-aria-components";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Dialog, DialogActions, DialogTrigger } from "../../ui/Dialog";
import { FormError, messageOf } from "./AccountSection";
import { Row } from "./Rows";
import styles from "./Settings.module.css";

/** A setting whose button asks first, for an action that can't be undone.
    `children` draws the question in the dialog. */
export function DangerRow({
	label,
	help,
	action,
	question,
	children,
}: {
	label: string;
	help: string;
	action: string;
	question: string;
	children: (close: () => void) => ReactNode;
}) {
	return (
		<Row label={label} help={help}>
			{() => (
				<DialogTrigger>
					<Button variant="dangerOutline" aria-label={label}>
						{t("dialog.opens", { action })}
					</Button>
					<Dialog title={question} role="alertdialog">
						{children}
					</Dialog>
				</DialogTrigger>
			)}
		</Row>
	);
}

/** What goes and what stays, what failed if anything, then Cancel and the
    action. */
export function ConfirmForm({
	action,
	error = null,
	isDisabled,
	isPending,
	onCancel,
	onConfirm,
	children,
}: {
	action: string;
	error?: Error | null;
	isDisabled?: boolean;
	isPending?: boolean;
	onCancel: () => void;
	onConfirm: () => void;
	children: ReactNode;
}) {
	const { locale } = useLocale();
	const message = error && messageOf(error, locale);
	return (
		<div className={styles.form}>
			{children}
			{message && <FormError>{message}</FormError>}
			<DialogActions>
				<Button onPress={onCancel}>{t("dialog.cancel")}</Button>
				<Button
					variant="danger"
					isDisabled={isDisabled}
					isPending={isPending}
					onPress={onConfirm}
				>
					{action}
				</Button>
			</DialogActions>
		</div>
	);
}
