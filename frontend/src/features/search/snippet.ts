// SPDX-License-Identifier: AGPL-3.0-only

import { createElement, type ReactNode } from "react";
import type { Segment } from "../../lib/apiTypes";

/** A search result's snippet as text, with its matching words in `<mark>`.
    The segments are text, never HTML. */
export function snippetNodes(snippet: readonly Segment[]): ReactNode[] {
	return snippet.map((segment, n) =>
		segment.match
			? createElement("mark", { key: n }, segment.text)
			: segment.text,
	);
}
