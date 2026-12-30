// SPDX-License-Identifier: AGPL-3.0-only

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useRef, useState } from "react";
import { openView } from "../../app/router";
import { api } from "../../lib/api";
import type { Source } from "../../lib/apiTypes";
import { IS_DEMO } from "../../lib/demo";
import { sentences, t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Dialog, DialogActions } from "../../ui/Dialog";
import { IconButton } from "../../ui/IconButton";
import { EllipsisIcon } from "../../ui/icons/icons";
import { afterFocusOn, Menu, MenuItem, MenuTrigger } from "../../ui/Menu";
import { TextField } from "../../ui/TextField";
import { sourceName } from "../sources/sources";
import { STATUS_KEY } from "../status/status";
import { toastFailure } from "../status/toastFailure";
import { SAVED_SEARCHES_KEY } from "./savedSearches";
import { isSearchable, MAX_NAME } from "./search";

export type SearchActionsProps = {
	/** The words, as typed. */
	q: string;
	/** The source filter, kept with the words. */
	source: Pick<Source, "id" | "title" | "kind" | "custom_title"> | null;
	/** Whether a filter is set that a saved search doesn't keep. */
	hasOtherFilters: boolean;
};

/** The search header's ⋯ menu, as a list's (product §5): Save search, which
    names the words and source filter, then opens the new view. */
export function SearchActions({
	q,
	source,
	hasOtherFilters,
}: SearchActionsProps) {
	const more = useRef<HTMLButtonElement>(null);
	const [isSaving, setSaving] = useState(false);
	return (
		<>
			<MenuTrigger>
				<IconButton ref={more} label={t("list.more")} icon={<EllipsisIcon />} />
				<Menu
					disabledKeys={isSearchable(q) && !IS_DEMO ? [] : ["save"]}
					onAction={() => afterFocusOn(more.current, () => setSaving(true))}
				>
					<MenuItem id="save">{t("saveSearch.open")}</MenuItem>
				</Menu>
			</MenuTrigger>
			<Dialog
				title={t("saveSearch.title")}
				isOpen={isSaving}
				onOpenChange={setSaving}
			>
				{(close) => (
					<SaveSearchForm
						q={q}
						source={source}
						hasOtherFilters={hasOtherFilters}
						onClose={close}
					/>
				)}
			</Dialog>
		</>
	);
}

function SaveSearchForm({
	q,
	source,
	hasOtherFilters,
	onClose,
}: SearchActionsProps & { onClose: () => void }) {
	const queryClient = useQueryClient();
	const [name, setName] = useState(() => q.trim().slice(0, MAX_NAME));
	const save = useMutation({
		mutationFn: () =>
			api("post", "/api/saved-searches", {
				body: { name, query: q, source_id: source?.id ?? null },
			}),
		onSuccess: (saved) => {
			onClose();
			void queryClient.invalidateQueries({ queryKey: SAVED_SEARCHES_KEY });
			// Its count comes with the next status.
			void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
			openView({ view: "saved", id: saved.id, itemId: null });
		},
		onError: (error) => toastFailure(error, t("saveSearch.failed")),
	});
	const submit = (event: FormEvent) => {
		event.preventDefault();
		if (name.trim()) save.mutate();
	};

	return (
		<form onSubmit={submit}>
			<TextField
				label={t("saveSearch.name")}
				description={sentences(
					source
						? t("saveSearch.helpSource", { source: sourceName(source) })
						: t("saveSearch.help"),
					hasOtherFilters && t("saveSearch.filters"),
				)}
				value={name}
				onChange={setName}
				maxLength={MAX_NAME}
				isRequired
				autoFocus
				autoComplete="off"
			/>
			<DialogActions>
				<Button onPress={onClose} isDisabled={save.isPending}>
					{t("dialog.cancel")}
				</Button>
				<Button
					type="submit"
					variant="primary"
					isPending={save.isPending}
					isDisabled={!name.trim()}
				>
					{t("dialog.save")}
				</Button>
			</DialogActions>
		</form>
	);
}
