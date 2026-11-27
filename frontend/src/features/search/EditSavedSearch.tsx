import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useId, useState } from "react";
import { openView } from "../../app/router";
import { ApiError, api } from "../../lib/api";
import type { SavedSearch } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Dialog, DialogActions } from "../../ui/Dialog";
import { Select } from "../../ui/Select";
import { TextField } from "../../ui/TextField";
import { showToast } from "../../ui/toasts";
import { ITEMS_KEY } from "../list/items";
import { SOURCES_KEY, sourceName } from "../sources/sources";
import { useSources } from "../sources/useSources";
import { isNetworkError, STATUS_KEY } from "../status/status";
import styles from "./Search.module.css";
import { SAVED_SEARCHES_KEY } from "./savedSearches";
import { isSearchable, MAX_NAME, MAX_QUERY } from "./search";

const ALL_SOURCES = "all";

/** A failure toast, unless the connection is lost: its banner shows then. */
const failed = (message: string) => (error: unknown) => {
	if (!isNetworkError(error)) showToast(message);
};

/** Changes a saved search's name, words or source, or deletes it. */
export function EditSavedSearch({
	saved,
	onClose,
}: {
	saved: SavedSearch;
	onClose: () => void;
}) {
	const queryClient = useQueryClient();
	const loaded = useSources().data;
	const sources = loaded ?? [];
	const [name, setName] = useState(saved.name);
	const [query, setQuery] = useState(saved.query);
	const [source, setSource] = useState(
		saved.source_id === null ? ALL_SOURCES : String(saved.source_id),
	);
	const [queryError, setQueryError] = useState<string | null>(null);
	const [isDeleting, setDeleting] = useState(false);
	// A source deleted meanwhile is no longer a choice: its saved searches
	// now cover every source.
	const options = [
		{ id: ALL_SOURCES, label: t("search.allSources") },
		...sources.map((s) => ({ id: String(s.id), label: sourceName(s) })),
	];
	const shown =
		!loaded || options.some((o) => o.id === source) ? source : ALL_SOURCES;
	const sourceId = shown === ALL_SOURCES ? null : Number(shown);
	const change = useMutation({
		mutationFn: () =>
			api("patch", "/api/saved-searches/{saved_search_id}", {
				path: { saved_search_id: saved.id },
				body: { name, query, source_id: sourceId },
			}),
		networkMode: "always",
		onSuccess: () => {
			onClose();
			void queryClient.invalidateQueries({ queryKey: SAVED_SEARCHES_KEY });
			// Other words or another source list and count other articles.
			if (query !== saved.query || sourceId !== saved.source_id) {
				void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
				void queryClient.invalidateQueries({ queryKey: ITEMS_KEY });
			}
		},
		onError: (error) => {
			// Only exclusions, say, which the server refuses.
			const code = error instanceof ApiError ? error.code : null;
			if (code === "validation_error") {
				setQueryError(t("savedSearch.nothingToSearch"));
			} else if (code === "not_found") {
				// Deleted elsewhere, the saved search or its source.
				showToast(t("savedSearch.gone"));
				void queryClient.invalidateQueries({ queryKey: SAVED_SEARCHES_KEY });
				void queryClient.invalidateQueries({ queryKey: SOURCES_KEY });
			} else failed(t("savedSearch.saveFailed"))(error);
		},
	});
	const submit = (event: FormEvent) => {
		event.preventDefault();
		if (!isSearchable(query)) setQueryError(t("savedSearch.nothingToSearch"));
		else if (name.trim()) change.mutate();
	};

	return (
		<>
			<form className={styles.form} onSubmit={submit}>
				<TextField
					label={t("saveSearch.name")}
					value={name}
					onChange={setName}
					maxLength={MAX_NAME}
					isRequired
					autoComplete="off"
				/>
				<TextField
					label={t("savedSearch.words")}
					description={t("savedSearch.wordsHelp")}
					value={query}
					onChange={(value) => {
						setQuery(value);
						setQueryError(null);
					}}
					maxLength={MAX_QUERY}
					isInvalid={queryError !== null}
					errorMessage={queryError ?? undefined}
					autoComplete="off"
					spellCheck="false"
				/>
				<Select
					label={t("search.source")}
					options={options}
					value={options.some((o) => o.id === source) ? source : ALL_SOURCES}
					onChange={setSource}
				/>
				<DialogActions>
					<Button
						variant="dangerOutline"
						onPress={() => setDeleting(true)}
						isDisabled={change.isPending}
					>
						{t("savedSearch.delete")}
					</Button>
					<Button onPress={onClose} isDisabled={change.isPending}>
						{t("dialog.cancel")}
					</Button>
					<Button
						type="submit"
						variant="primary"
						isPending={change.isPending}
						isDisabled={!name.trim()}
					>
						{t("dialog.save")}
					</Button>
				</DialogActions>
			</form>
			{isDeleting && (
				<DeleteSavedSearch saved={saved} onClose={() => setDeleting(false)} />
			)}
		</>
	);
}

/** The confirmation; once deleted, the stream opens. */
function DeleteSavedSearch({
	saved,
	onClose,
}: {
	saved: SavedSearch;
	onClose: () => void;
}) {
	const queryClient = useQueryClient();
	const id = useId();
	const remove = useMutation({
		mutationFn: () =>
			api("delete", "/api/saved-searches/{saved_search_id}", {
				path: { saved_search_id: saved.id },
			}).catch((error: unknown) => {
				// Deleted elsewhere already: what was asked holds.
				if (!(error instanceof ApiError && error.code === "not_found"))
					throw error;
			}),
		networkMode: "always",
		onSuccess: () => {
			openView({ view: "stream", itemId: null });
			showToast(t("savedSearch.deleted", { name: saved.name }));
			void queryClient.invalidateQueries({ queryKey: SAVED_SEARCHES_KEY });
		},
		onError: failed(t("savedSearch.deleteFailed")),
	});
	return (
		<Dialog
			title={t("savedSearch.deleteTitle", { name: saved.name })}
			role="alertdialog"
			aria-describedby={id}
			isOpen
			onOpenChange={(isOpen) => isOpen || onClose()}
		>
			{(close) => (
				<>
					<p id={id}>{t("savedSearch.deleteHelp")}</p>
					<DialogActions>
						<Button onPress={close} isDisabled={remove.isPending}>
							{t("dialog.cancel")}
						</Button>
						<Button
							variant="danger"
							onPress={() => remove.mutate()}
							isPending={remove.isPending}
						>
							{t("savedSearch.deleteConfirm")}
						</Button>
					</DialogActions>
				</>
			)}
		</Dialog>
	);
}
