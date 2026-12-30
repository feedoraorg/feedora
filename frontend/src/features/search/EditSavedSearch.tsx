// SPDX-License-Identifier: AGPL-3.0-only

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { openView } from "../../app/router";
import { ApiError, api } from "../../lib/api";
import type { SavedSearch } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { DeleteDialog } from "../../ui/DeleteDialog";
import { DialogActions } from "../../ui/Dialog";
import { focusInvalid } from "../../ui/focusInvalid";
import { Select } from "../../ui/Select";
import { TextField } from "../../ui/TextField";
import { showToast } from "../../ui/toasts";
import { ITEMS_KEY } from "../list/items";
import { SOURCES_KEY, sourceName } from "../sources/sources";
import { useSources } from "../sources/useSources";
import { STATUS_KEY } from "../status/status";
import { toastFailure } from "../status/toastFailure";
import styles from "./Search.module.css";
import { SAVED_SEARCHES_KEY } from "./savedSearches";
import { isSearchable, MAX_NAME, MAX_QUERY } from "./search";

const ALL_SOURCES = "all";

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
	// As the form opened: only what the user changed since is sent, which leaves
	// what another device saved meanwhile.
	const [opened] = useState(saved);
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
				body: {
					name: name === opened.name ? undefined : name,
					query: query === opened.query ? undefined : query,
					// Null, for every source, is sent too.
					source_id: sourceId === opened.source_id ? undefined : sourceId,
				},
			}),
		onSuccess: (now) => {
			onClose();
			void queryClient.invalidateQueries({ queryKey: SAVED_SEARCHES_KEY });
			// Other words or another source list and count other articles.
			if (now.query !== opened.query || now.source_id !== opened.source_id) {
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
			} else toastFailure(error, t("savedSearch.saveFailed"));
		},
	});
	const submit = (event: FormEvent<HTMLFormElement>) => {
		event.preventDefault();
		const form = event.currentTarget;
		if (!isSearchable(query)) {
			setQueryError(t("savedSearch.nothingToSearch"));
			focusInvalid(form);
		} else if (name.trim())
			change.mutate(undefined, { onError: () => focusInvalid(form) });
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
	const remove = useMutation({
		mutationFn: () =>
			api("delete", "/api/saved-searches/{saved_search_id}", {
				path: { saved_search_id: saved.id },
			}).catch((error: unknown) => {
				// Deleted elsewhere already: what was asked holds.
				if (!(error instanceof ApiError && error.code === "not_found"))
					throw error;
			}),
		onSuccess: () => {
			openView({ view: "stream", itemId: null });
			showToast(t("savedSearch.deleted", { name: saved.name }));
			void queryClient.invalidateQueries({ queryKey: SAVED_SEARCHES_KEY });
		},
		onError: (error) => toastFailure(error, t("savedSearch.deleteFailed")),
	});
	return (
		<DeleteDialog
			title={t("savedSearch.deleteTitle", { name: saved.name })}
			help={t("savedSearch.deleteHelp")}
			action={t("savedSearch.deleteConfirm")}
			isPending={remove.isPending}
			onDelete={() => remove.mutate()}
			onClose={onClose}
		/>
	);
}
