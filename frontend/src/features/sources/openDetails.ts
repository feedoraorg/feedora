// SPDX-License-Identifier: AGPL-3.0-only

import { openView } from "../../app/router";

/** What the details open on: the details, the address form, a new analysis
    of the page (a source read with rules), or the delete confirmation over
    the details. */
export type DetailsMode = "details" | "editUrl" | "analyze" | "delete";

// The mode the next details open on, from a source's notice. Kept apart
// from the details, so that the lists that open them don't load them.
let pendingMode: { id: number; mode: DetailsMode } | null = null;

/** Opens source `id`'s details on the Sources page (product §2), on `mode`:
    a list's ⋯ › Source details, or its notice's Edit URL, Analyze again or
    Delete. */
export function openSourceDetails(id: number, mode: DetailsMode = "details") {
	pendingMode = { id, mode };
	openView({ view: "sources", id });
}

/** The mode source `id`'s details open on, kept until `clearMode`. */
export function modeOf(id: number): DetailsMode {
	return pendingMode?.id === id ? pendingMode.mode : "details";
}

export function clearMode() {
	pendingMode = null;
}
