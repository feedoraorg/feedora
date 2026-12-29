// SPDX-License-Identifier: AGPL-3.0-only

import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import type { ListView } from "../../app/boot";
import type { Source } from "../../lib/apiTypes";
import { SOURCES_KEY } from "../sources/sources";
import { useSources } from "../sources/useSources";
import { STATUS_INTERVAL } from "../status/status";

/** How often the sources are fetched again while a view waits, and for how
    long before the status poll's pace takes over. */
const FIRST_FETCH_POLL = 2000;
const FIRST_FETCH_WATCH = 120_000;

/** Whether the view waits for a source's first fetch, which brings its first
    articles: Add stores a feed's own, but none of another kind nor of an
    OPML import (architecture §7). A source view waits for its
    source; Stream only until a first source is fetched, as later ones show
    in it through "N new" (a site's bot check can hold one back for hours).
    Saved pages is never fetched, and a paused or gone source never will be. */
export function awaitsFirstFetch(
	view: ListView,
	sources: readonly Pick<Source, "id" | "kind" | "status" | "fetched">[] = [],
): boolean {
	const fetchable = sources.filter((source) => source.kind !== "pages");
	const waits = (source: (typeof fetchable)[number]) =>
		source.status === "active" && !source.fetched;
	if (view.view === "source") {
		return fetchable.some((source) => source.id === view.id && waits(source));
	}
	return (
		view.view === "stream" &&
		fetchable.some(waits) &&
		!fetchable.some((source) => source.fetched)
	);
}

/** awaitsFirstFetch() for the shown view, with the sources fetched again
    every 2 s while it waits and `isWatching`, for 2 minutes, then at the
    status poll's pace. */
export function useFirstFetch(view: ListView, isWatching: boolean): boolean {
	const queryClient = useQueryClient();
	const isWaiting = awaitsFirstFetch(view, useSources().data);
	const shouldPoll = isWaiting && isWatching;
	useEffect(() => {
		if (!shouldPoll) return;
		const started = Date.now();
		let timer: ReturnType<typeof setTimeout>;
		const poll = () => {
			const late = Date.now() - started >= FIRST_FETCH_WATCH;
			timer = setTimeout(
				() => {
					void queryClient.refetchQueries({ queryKey: SOURCES_KEY });
					poll();
				},
				late ? STATUS_INTERVAL : FIRST_FETCH_POLL,
			);
		};
		poll();
		return () => clearTimeout(timer);
	}, [shouldPoll, queryClient]);
	return isWaiting;
}
