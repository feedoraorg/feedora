import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useId, useState } from "react";
import { openView } from "../../app/router";
import { ApiError, api } from "../../lib/api";
import type { Category } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Dialog, DialogActions } from "../../ui/Dialog";
import { TextField } from "../../ui/TextField";
import { showToast } from "../../ui/toasts";
import { SOURCES_KEY } from "../sources/sources";
import { isNetworkError, STATUS_KEY } from "../status/status";
import styles from "./Categories.module.css";
import { CATEGORIES_KEY, MAX_CATEGORY } from "./categories";

/** A failure toast, unless the connection is lost: its banner shows then. */
const failed = (message: string) => (error: unknown) => {
	if (!isNetworkError(error)) showToast(message);
};

/** Renames a category, or deletes it (product §5, A category's view). */
export function EditCategory({
	category,
	onClose,
}: {
	category: Category;
	onClose: () => void;
}) {
	const queryClient = useQueryClient();
	const [name, setName] = useState(category.name);
	const [error, setError] = useState<string | null>(null);
	const [isDeleting, setDeleting] = useState(false);
	const rename = useMutation({
		mutationFn: () =>
			api("patch", "/api/categories/{category_id}", {
				path: { category_id: category.id },
				body: { name },
			}),
		networkMode: "always",
		onSuccess: () => {
			onClose();
			void queryClient.invalidateQueries({ queryKey: CATEGORIES_KEY });
		},
		onError: (failure) => {
			const code = failure instanceof ApiError ? failure.code : null;
			if (code === "category_exists") setError(t("category.exists"));
			else if (code === "not_found") {
				// Deleted elsewhere, or by its last source leaving it.
				showToast(t("category.gone"));
				void queryClient.invalidateQueries({ queryKey: CATEGORIES_KEY });
			} else failed(t("category.saveFailed"))(failure);
		},
	});
	const submit = (event: FormEvent) => {
		event.preventDefault();
		if (name.trim()) rename.mutate();
	};

	return (
		<>
			<form className={styles.form} onSubmit={submit}>
				<TextField
					label={t("category.name")}
					value={name}
					onChange={(value) => {
						setName(value);
						setError(null);
					}}
					maxLength={MAX_CATEGORY}
					isRequired
					isInvalid={error !== null}
					errorMessage={error ?? undefined}
					autoComplete="off"
				/>
				<DialogActions>
					<Button
						variant="dangerOutline"
						onPress={() => setDeleting(true)}
						isDisabled={rename.isPending}
					>
						{t("category.delete")}
					</Button>
					<Button onPress={onClose} isDisabled={rename.isPending}>
						{t("dialog.cancel")}
					</Button>
					<Button
						type="submit"
						variant="primary"
						isPending={rename.isPending}
						isDisabled={!name.trim()}
					>
						{t("dialog.save")}
					</Button>
				</DialogActions>
			</form>
			{isDeleting && (
				<DeleteCategory
					category={category}
					onClose={() => setDeleting(false)}
				/>
			)}
		</>
	);
}

/** The confirmation; once deleted, the stream opens. */
function DeleteCategory({
	category,
	onClose,
}: {
	category: Category;
	onClose: () => void;
}) {
	const queryClient = useQueryClient();
	const id = useId();
	const remove = useMutation({
		mutationFn: () =>
			api("delete", "/api/categories/{category_id}", {
				path: { category_id: category.id },
			}).catch((error: unknown) => {
				// Deleted elsewhere already: what was asked holds.
				if (!(error instanceof ApiError && error.code === "not_found"))
					throw error;
			}),
		networkMode: "always",
		onSuccess: () => {
			openView({ view: "stream", itemId: null });
			showToast(t("category.deleted", { name: category.name }));
			void queryClient.invalidateQueries({ queryKey: CATEGORIES_KEY });
			// Its sources are left without one, and its count goes.
			void queryClient.invalidateQueries({ queryKey: SOURCES_KEY });
			void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
		},
		onError: failed(t("category.deleteFailed")),
	});
	return (
		<Dialog
			title={t("category.deleteTitle", { name: category.name })}
			role="alertdialog"
			aria-describedby={id}
			isOpen
			onOpenChange={(isOpen) => isOpen || onClose()}
		>
			{(close) => (
				<>
					<p id={id}>{t("category.deleteHelp")}</p>
					<DialogActions>
						<Button onPress={close} isDisabled={remove.isPending}>
							{t("dialog.cancel")}
						</Button>
						<Button
							variant="danger"
							onPress={() => remove.mutate()}
							isPending={remove.isPending}
						>
							{t("category.deleteConfirm")}
						</Button>
					</DialogActions>
				</>
			)}
		</Dialog>
	);
}
