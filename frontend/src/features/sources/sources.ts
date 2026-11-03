import type { Source } from "../../lib/apiTypes";

export const SOURCES_KEY = ["sources"] as const;

/** How long every fetch of a source must have failed before it shows a
    warning. */
export const WARNING_AFTER = 3 * 24 * 60 * 60 * 1000;

export type SourceState = "failing" | "paused" | "gone";

/** The state a source shows next to its name, if any, at time `now`. */
export function sourceState(
	source: Pick<Source, "status" | "error_since">,
	now: number,
): SourceState | null {
	if (source.status !== "active") return source.status;
	const since = source.error_since && Date.parse(source.error_since);
	return since && now - since >= WARNING_AFTER ? "failing" : null;
}
