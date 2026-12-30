// SPDX-License-Identifier: AGPL-3.0-only

import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useRef } from "react";
import type { ListRoute } from "../../app/router";
import { api, retryServerErrors } from "../../lib/api";
import { t } from "../../lib/i18n";
import { Rows } from "../list/ItemList";
import listStyles from "../list/ItemList.module.css";
import { ITEMS_KEY, loadOverChanges, pageWith } from "../list/items";
import { changesNow } from "../list/state";
import { useStatus } from "../status/useStatus";

export type SimilarPaneProps = {
	route: Extract<ListRoute, { view: "similar" }>;
	header: (controls: ReactNode) => ReactNode;
	/** Back to the top, from the shell, which keeps its controls out of
	    this chunk's share of the libraries (vite.config.ts). */
	backToTop: ReactNode;
	className?: string;
};

/** More like this (product §7): the articles nearest one across the archive,
    most similar first, in one page, without Unread | All or an order. Its
    key is a list's, so that reading or starring an article patches its row
    here too. */
export function SimilarPane({
	route,
	header,
	backToTop,
	className,
}: SimilarPaneProps) {
	const timeZone = useStatus().data?.time_zone ?? "UTC";
	const pane = useRef<HTMLElement>(null);
	const queryClient = useQueryClient();
	const similar = useInfiniteQuery({
		queryKey: [...ITEMS_KEY, "similar", route.id],
		queryFn: async ({ signal }) => ({
			...(await loadOverChanges(
				() =>
					api("get", "/api/items/{item_id}/similar", {
						signal,
						path: { item_id: route.id },
					}),
				pageWith,
				changesNow(queryClient),
			)),
			next_cursor: null,
		}),
		initialPageParam: null,
		getNextPageParam: () => null,
		retry: retryServerErrors,
		// As the lists: rows never move under the user.
		staleTime: Infinity,
		gcTime: 0,
		refetchOnWindowFocus: false,
		refetchOnReconnect: false,
	});
	return (
		<section ref={pane} className={className} aria-label={t("pane.list")}>
			{header(null)}
			<Rows
				route={route}
				query={similar}
				empty={
					<p role="status" className={listStyles.empty}>
						{t("similar.none")}
					</p>
				}
				timeZone={timeZone}
				scrollRoot={pane}
			/>
			{backToTop}
		</section>
	);
}
