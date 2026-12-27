// SPDX-License-Identifier: AGPL-3.0-only

import type { QueryClient } from "@tanstack/react-query";
import { navigate } from "../../app/router";
import { api } from "../../lib/api";
import type { Item, SavedPage, Source } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { showToast } from "../../ui/toasts";
import { ITEMS_KEY } from "../list/items";
import { SOURCES_KEY } from "../sources/sources";
import { STATUS_KEY } from "../status/status";

/** Saves the page at `url` as an article, then refreshes the lists it shows
    in: Stream and Saved pages, as a new article or one shown again. */
export async function savePage(
	queryClient: QueryClient,
	url: string,
): Promise<SavedPage> {
	const saved = await api("post", "/api/pages", { body: { url } });
	// Even when the view that saved closed meanwhile: the article is stored.
	void queryClient.invalidateQueries({ queryKey: ITEMS_KEY });
	void queryClient.invalidateQueries({ queryKey: SOURCES_KEY });
	void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
	return saved;
}

/** "Saved · Open", or "Already in Feedora · Open" for a page that was already
    an article; Open shows it in Saved pages. */
export function announceSaved(saved: SavedPage): void {
	showToast(t(saved.known ? "pages.known" : "pages.saved"), {
		action: { label: t("toast.open"), onAction: () => openSaved(saved) },
	});
}

/** Shows the saved article in Saved pages. */
export function openSaved(saved: SavedPage, { replace = false } = {}): void {
	navigate(
		{ view: "source", id: saved.source.id, itemId: saved.item_id },
		{ replace },
	);
}

/** The Save to Feedora bookmarklet: opens this Feedora's /save page with the
    address of the page it is used on. */
export function bookmarklet(origin: string): string {
	const save = JSON.stringify(`${origin}/save?url=`);
	return `javascript:void(window.open(${save}+encodeURIComponent(location.href)))`;
}

/** Whether the article is in Saved pages, and if so the source it stays in
    once deleted from there: null when it is only a saved page. */
export function savedPageOf(
	item: Pick<Item, "sources">,
	sources: Pick<Source, "id" | "kind">[] | undefined,
): { staysIn: string | null } | null {
	const pages = sources?.find((source) => source.kind === "pages");
	if (!pages || !item.sources.some((source) => source.id === pages.id)) {
		return null;
	}
	const other = item.sources.find((source) => source.id !== pages.id);
	return { staysIn: other?.title ?? null };
}
