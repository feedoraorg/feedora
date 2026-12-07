import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useRef, useState } from "react";
import { openView } from "../../app/router";
import { api } from "../../lib/api";
import type { Source } from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Dialog, DialogActions } from "../../ui/Dialog";
import { IconButton } from "../../ui/IconButton";
import { EllipsisIcon } from "../../ui/icons/icons";
import { afterFocusOn, Menu, MenuItem, MenuTrigger } from "../../ui/Menu";
import { TextField } from "../../ui/TextField";
import { showToast } from "../../ui/toasts";
import { patchItems } from "../list/items";
import { sourceName } from "../sources/sources";
import { isNetworkError, STATUS_KEY } from "../status/status";
import { SAVED_SEARCHES_KEY } from "./savedSearches";
import { isSearchable, MAX_NAME, type searchQuery } from "./search";

export type SearchActionsProps = {
	/** The words, as typed. */
	q: string;
	/** The source filter, kept with the words. */
	source: Pick<Source, "id" | "title" | "kind" | "custom_title"> | null;
};

/** The search's words and filters, without its order. */
type Query = Omit<ReturnType<typeof searchQuery>, "order">;

/** The search header's ⋯ menu, as a list's (product §5): Save search, which
    names the words and source filter, then opens the new view; Pick these N,
    which picks the results, most relevant first, for a deep-dive digest.
    `found` is how many results show, and `more` whether others follow. */
export function SearchActions({
	q,
	source,
	query,
	found,
	more: hasMore,
}: SearchActionsProps & { query: Query; found: number; more: boolean }) {
	const more = useRef<HTMLButtonElement>(null);
	const [isSaving, setSaving] = useState(false);
	const pick = usePickSearch();
	const count = Math.min(found, MOST_PICKED);
	const disabled = [
		...(isSearchable(q) ? [] : ["save"]),
		...(isSearchable(q) && found > 0 ? [] : ["pick"]),
	];
	return (
		<>
			<MenuTrigger>
				<IconButton ref={more} label={t("list.more")} icon={<EllipsisIcon />} />
				<Menu
					disabledKeys={disabled}
					onAction={(key) =>
						key === "pick"
							? pick(query)
							: afterFocusOn(more.current, () => setSaving(true))
					}
				>
					<MenuItem id="save">{t("saveSearch.open")}</MenuItem>
					<MenuItem id="pick">
						{hasMore && found < MOST_PICKED
							? t("search.pickBest", { count: MOST_PICKED })
							: plural("search.pickThese", hasMore ? MOST_PICKED : count)}
					</MenuItem>
				</Menu>
			</MenuTrigger>
			<Dialog
				title={t("saveSearch.title")}
				isOpen={isSaving}
				onOpenChange={setSaving}
			>
				{(close) => <SaveSearchForm q={q} source={source} onClose={close} />}
			</Dialog>
		</>
	);
}

/** The most results Pick these N picks: a themed digest's stories. */
const MOST_PICKED = 200;

/** Picks the search's results, with a toast that opens Picked or undoes
    it: Picked as it was before, each pick at its own time. */
function usePickSearch() {
	const queryClient = useQueryClient();
	return async (query: Query) => {
		const failed = (error: unknown) => {
			if (!isNetworkError(error)) showToast(t("item.changeFailed"));
		};
		try {
			const before = await api("get", "/api/picks");
			const { ids } = await api("post", "/api/items/pick-search", { query });
			patchItems(queryClient, ids, { picked: true });
			void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
			showToast(plural("search.picked", ids.length), {
				action: {
					label: t("search.openPicked"),
					onAction: () => openView({ view: "picked", itemId: null }),
				},
				onUndo: async () => {
					try {
						await api("put", "/api/picks", { body: before });
						patchItems(queryClient, ids, { picked: false });
						void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
					} catch (error) {
						failed(error);
					}
				},
			});
		} catch (error) {
			failed(error);
		}
	};
}

function SaveSearchForm({
	q,
	source,
	onClose,
}: SearchActionsProps & { onClose: () => void }) {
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
			openView({ view: "saved", id: saved.id, itemId: null });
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
