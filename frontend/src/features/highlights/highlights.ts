// SPDX-License-Identifier: AGPL-3.0-only

// Making and removing highlights: the server's answer patches the open
// article in the cache, after an optimistic change that a failure rolls
// back (architecture §14, Data).

import type { InfiniteData, QueryClient } from "@tanstack/react-query";
import { onRequestError } from "../../app/queryClient";
import { ApiError, api } from "../../lib/api";
import type { Highlight, HighlightPage, Item } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { showToast } from "../../ui/toasts";
import { itemKey } from "../list/items";
import { isNetworkError, STATUS_KEY } from "../status/status";
import { toastFailure } from "../status/toastFailure";
import type { Anchor } from "./anchor";
import { sending } from "./pending";

/** The Highlights view's pages, by search (HighlightsPane). */
export const HIGHLIGHTS_KEY = ["highlights"] as const;

// A highlight shown before the server has given it an id.
let nextDraft = -1;

function patch(
	queryClient: QueryClient,
	itemId: number,
	change: (highlights: Highlight[]) => Highlight[],
): void {
	queryClient.setQueryData<Item>(itemKey(itemId), (item) =>
		item ? { ...item, highlights: change(item.highlights) } : item,
	);
}

const inReadingOrder = (highlights: Highlight[]) =>
	[...highlights].sort((a, b) => a.start - b.start || a.id - b.id);

type Making = { merges?: number[]; note?: string | null };

/** Highlights `anchor` in the article, in place of the highlights `merges`
    names, with `note`. Resolves to the stored highlight, or null after a
    failure, which is rolled back and said. */
export async function makeHighlight(
	queryClient: QueryClient,
	itemId: number,
	anchor: Anchor,
	making: Making = {},
): Promise<Highlight | null> {
	try {
		return await storeHighlight(queryClient, itemId, anchor, making);
	} catch (error) {
		void toastFailure(
			error,
			error instanceof ApiError && error.code === "notes_too_long"
				? error.message
				: t("highlights.failed"),
		);
		return null;
	}
}

/** As makeHighlight, but a failure, once rolled back, is thrown. */
async function storeHighlight(
	queryClient: QueryClient,
	itemId: number,
	anchor: Anchor,
	{ merges = [], note = null }: Making,
): Promise<Highlight> {
	// An answer on its way may predate the change and undo it.
	void queryClient.cancelQueries({ queryKey: itemKey(itemId) });
	const before = queryClient.getQueryData<Item>(itemKey(itemId))?.highlights;
	const merged = before?.filter((highlight) => merges.includes(highlight.id));
	const draft: Highlight = {
		...anchor,
		id: nextDraft--,
		item_id: itemId,
		note:
			[...(merged ?? []).map((highlight) => highlight.note), note]
				.filter((text): text is string => Boolean(text?.trim()))
				.join("\n") || null,
		created_at: new Date().toISOString(),
	};
	patch(queryClient, itemId, (highlights) =>
		inReadingOrder([
			...highlights.filter((highlight) => !merges.includes(highlight.id)),
			draft,
		]),
	);
	try {
		const stored = await sending(itemId, () =>
			api("post", "/api/items/{item_id}/highlights", {
				path: { item_id: itemId },
				body: { ...anchor, note, merges: merges.filter((id) => id > 0) },
				isQuick: true,
			}),
		);
		patch(queryClient, itemId, (highlights) =>
			inReadingOrder([
				...highlights.filter(
					(highlight) =>
						highlight.id !== draft.id && highlight.id !== stored.id,
				),
				stored,
			]),
		);
		void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
		void queryClient.invalidateQueries({ queryKey: HIGHLIGHTS_KEY });
		return stored;
	} catch (error) {
		patch(queryClient, itemId, (highlights) =>
			inReadingOrder([
				...highlights.filter((highlight) => highlight.id !== draft.id),
				...(merged ?? []).filter(
					(highlight) => !highlights.some((shown) => shown.id === highlight.id),
				),
			]),
		);
		onRequestError(error);
		throw error;
	}
}

/** Removes the highlight, with a toast whose Undo makes it again. */
export async function removeHighlight(
	queryClient: QueryClient,
	highlight: Highlight,
): Promise<void> {
	const { id, item_id: itemId } = highlight;
	const hide = () =>
		patch(queryClient, itemId, (highlights) =>
			highlights.filter((shown) => shown.id !== id),
		);
	const show = (back: Highlight) =>
		patch(queryClient, itemId, (highlights) =>
			highlights.some((shown) => shown.id === back.id)
				? highlights
				: inReadingOrder([...highlights, back]),
		);
	// Back already, after the removal failed.
	const isShown = () =>
		queryClient
			.getQueryData<Item>(itemKey(itemId))
			?.highlights.some((shown) => shown.id === id);
	void queryClient.cancelQueries({ queryKey: itemKey(itemId) });
	hide();
	// It leaves the Highlights view at once.
	queryClient.setQueriesData<InfiniteData<HighlightPage>>(
		{ queryKey: HIGHLIGHTS_KEY },
		(data) =>
			data && {
				...data,
				pages: data.pages.map((page) => ({
					...page,
					highlights: page.highlights.filter((row) => row.id !== id),
				})),
			},
	);
	const undo = async () => {
		const { quote, prefix, suffix, start, note } = highlight;
		// Shown again at once, but sent only once the removal has its answer:
		// overtaken, the removal would delete the highlight it had found again.
		const draft = { ...highlight, id: nextDraft-- };
		if (!isShown()) show(draft);
		const outcome = await removal;
		patch(queryClient, itemId, (highlights) =>
			highlights.filter((shown) => shown.id !== draft.id),
		);
		if (outcome === "kept") return;
		// No answer: it may be gone all the same. Sent again, one that is still
		// there comes back as it is.
		if (outcome === "unknown") hide();
		const made = await makeHighlight(
			queryClient,
			itemId,
			{ quote, prefix, suffix, start },
			{ note },
		);
		if (!made && outcome === "unknown") show(highlight);
	};
	showToast(t("highlights.removed"), { onUndo: () => void undo() });
	const removal =
		id < 0 ? "removed" : sendRemoval(queryClient, highlight, show);
	await removal;
}

/** How a removal ended: `unknown` without an answer. */
type Removal = "removed" | "kept" | "unknown";

/** Sends the removal; one that fails, or whose note was changed since the page
    showed it, is told and put back with `show`. */
async function sendRemoval(
	queryClient: QueryClient,
	highlight: Highlight,
	show: (highlight: Highlight) => void,
): Promise<Removal> {
	const { id, item_id: itemId, note } = highlight;
	try {
		await sending(itemId, () =>
			api("delete", "/api/highlights/{highlight_id}", {
				path: { highlight_id: id },
				body: { was: note },
				isQuick: true,
			}),
		);
		void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
		return "removed";
	} catch (error) {
		onRequestError(error);
		void queryClient.invalidateQueries({ queryKey: HIGHLIGHTS_KEY });
		// Removed already, on another device.
		if (isGone(error)) return "removed";
		if (error instanceof ApiError && error.code === "note_changed") {
			if (!(await reread(queryClient, highlight))) show(highlight);
			showToast(t("highlights.keptNote"));
			return "kept";
		}
		show(highlight);
		toastFailure(error, t("highlights.removeFailed"));
		return isNetworkError(error) ? "unknown" : "kept";
	}
}

/** Gives the highlight `note`; an empty one removes it. Shown at once; a
    failure is rolled back and thrown. Its `note` is what the page showed: one
    changed since is a `note_changed`. The same note is sent only when
    `isUnsure`, as the server may have another. */
export async function changeNote(
	queryClient: QueryClient,
	highlight: Highlight,
	note: string,
	isUnsure = false,
): Promise<void> {
	const { id, item_id: itemId } = highlight;
	const kept = note.trim() ? note : null;
	if (kept === highlight.note && !isUnsure) return;
	void queryClient.cancelQueries({ queryKey: itemKey(itemId) });
	const set = (value: string | null) =>
		patch(queryClient, itemId, (highlights) =>
			highlights.map((shown) =>
				shown.id === id ? { ...shown, note: value } : shown,
			),
		);
	set(kept);
	try {
		const stored = await sending(itemId, () =>
			api("patch", "/api/highlights/{highlight_id}", {
				path: { highlight_id: id },
				body: { note: kept, was: highlight.note },
				isQuick: true,
			}),
		);
		set(stored.note);
		void queryClient.invalidateQueries({ queryKey: HIGHLIGHTS_KEY });
	} catch (error) {
		// Removed meanwhile, on another device or in another tab.
		if (isGone(error)) {
			patch(queryClient, itemId, (highlights) =>
				highlights.filter((shown) => shown.id !== id),
			);
			void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
			void queryClient.invalidateQueries({ queryKey: HIGHLIGHTS_KEY });
		} else set(highlight.note);
		onRequestError(error);
		throw error;
	}
}

const isGone = (error: unknown) =>
	error instanceof ApiError && error.code === "not_found";

/** The highlight as the server has it, shown from now on; null when it's gone
    or can't be read. */
async function reread(
	queryClient: QueryClient,
	{ id, item_id: itemId }: Highlight,
): Promise<Highlight | null> {
	try {
		const { highlights } = await api("get", "/api/items/{item_id}", {
			path: { item_id: itemId },
		});
		patch(queryClient, itemId, () => highlights);
		return highlights.find((highlight) => highlight.id === id) ?? null;
	} catch {
		return null;
	}
}

/** What saves a note's text, as often as it takes: resolves to null once
    saved, else to why it wasn't. A highlight that could not be made, or was
    removed meanwhile, is made again first. A note changed meanwhile is given
    with the reason, and the next save replaces it; one that an earlier save
    of this box stored, its answer lost, is replaced at once. */
export function noteSaver(
	queryClient: QueryClient,
	itemId: number,
	{ quote, prefix, suffix, start }: Anchor,
	highlight: Highlight | Promise<Highlight | null>,
	merges: number[] = [],
): (note: string) => Promise<string | null> {
	const anchor = { quote, prefix, suffix, start };
	let target: Highlight | null | Promise<Highlight | null> = highlight;
	// The notes whose save failed: the server may have stored any of them.
	const unsure = new Set<string>();
	const save = async (note: string): Promise<string | null> => {
		try {
			target = await target;
			target ??= await storeHighlight(queryClient, itemId, anchor, { merges });
			await changeNote(queryClient, target, note, unsure.size > 0);
			return null;
		} catch (error) {
			if (target && isGone(error)) {
				target = null;
				// It had only its note to lose, already wanted gone.
				if (!note.trim()) return null;
				return t("highlights.noteGone");
			}
			if (
				target &&
				error instanceof ApiError &&
				error.code === "note_changed"
			) {
				const shown = await target;
				const current = shown && (await reread(queryClient, shown));
				if (!current) return error.message;
				target = current;
				// Once each, so that two devices can't go on replacing it.
				if (unsure.delete(current.note ?? "")) return save(note);
				return [error.message, current.note].filter(Boolean).join("\n\n");
			}
			// As the server keeps it.
			unsure.add(note.trim());
			return error instanceof ApiError && isNetworkError(error)
				? error.message
				: t("highlights.noteFailed");
		}
	};
	return save;
}
