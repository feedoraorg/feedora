import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { navigate } from "../../app/router";
import { api } from "../../lib/api";
import type { Source } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Dialog, DialogActions, DialogTrigger } from "../../ui/Dialog";
import { IconButton } from "../../ui/IconButton";
import { PlusIcon } from "../../ui/icons/icons";
import { TextField } from "../../ui/TextField";
import { showToast } from "../../ui/toasts";
import { sourceName } from "../sources/sources";
import { isNetworkError, STATUS_KEY } from "../status/status";
import { SAVED_SEARCHES_KEY } from "./savedSearches";
import { isSearchable, MAX_NAME } from "./search";

export type SaveSearchButtonProps = {
	/** The words, as typed. */
	q: string;
	/** The source filter, kept with the words. */
	source: Pick<Source, "id" | "title" | "kind" | "custom_title"> | null;
};

/** Save search: names the words and source filter, then opens the new view. */
export function SaveSearchButton({ q, source }: SaveSearchButtonProps) {
	return (
		<DialogTrigger>
			<IconButton
				label={t("saveSearch.open")}
				icon={<PlusIcon />}
				isDisabled={!isSearchable(q)}
			/>
			<Dialog title={t("saveSearch.title")}>
				{(close) => <SaveSearchForm q={q} source={source} onClose={close} />}
			</Dialog>
		</DialogTrigger>
	);
}

function SaveSearchForm({
	q,
	source,
	onClose,
}: SaveSearchButtonProps & { onClose: () => void }) {
	const queryClient = useQueryClient();
	const [name, setName] = useState(() => q.trim().slice(0, MAX_NAME));
	const save = useMutation({
		mutationFn: () =>
			api("post", "/api/saved-searches", {
				body: { name, query: q, source_id: source?.id ?? null },
			}),
		networkMode: "always",
		onSuccess: (saved) => {
			onClose();
			void queryClient.invalidateQueries({ queryKey: SAVED_SEARCHES_KEY });
			// Its count comes with the next status.
			void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
			navigate({ view: "saved", id: saved.id, itemId: null });
		},
		onError: (error) => {
			// A lost connection shows its banner instead.
			if (!isNetworkError(error)) showToast(t("saveSearch.failed"));
		},
	});
	const submit = (event: FormEvent) => {
		event.preventDefault();
		if (name.trim()) save.mutate();
	};

	return (
		<form onSubmit={submit}>
			<TextField
				label={t("saveSearch.name")}
				description={
					source
						? t("saveSearch.helpSource", { source: sourceName(source) })
						: t("saveSearch.help")
				}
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
