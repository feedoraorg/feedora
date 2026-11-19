import type { Topic } from "../../lib/apiTypes";
import type { Marks } from "./TopicPreview";

/** What the topic editor holds: its fields and the preview rows marked. */
export type TopicDraft = {
	name: string;
	description: string;
	keywords: string;
	marks: Marks;
};

/** The unsaved work of a topic editor closed by Escape, Back or a click
    outside, by topic id ("new" for New topic), until the editor opens again,
    with the saved fields it started from. In memory: a reload drops it. */
const drafts = new Map<
	number | "new",
	{ base: TopicDraft; draft: TopicDraft }
>();

const keyOf = (topic?: Topic) => topic?.id ?? "new";

const sameFields = (a: TopicDraft, b: TopicDraft) =>
	a.name === b.name &&
	a.description === b.description &&
	a.keywords === b.keywords;

/** The fields of a topic as saved, or empty for a new one. */
export function savedDraft(topic?: Topic): TopicDraft {
	return {
		name: topic?.name ?? "",
		description: topic?.description ?? "",
		keywords: topic?.keywords ?? "",
		marks: new Map(),
	};
}

/** The draft kept for `topic`, else its saved fields. A draft started from
    fields saved differently since (in another tab, or a topic deleted whose
    id came back) is dropped: restoring it would undo that change. */
export function openDraft(topic?: Topic): TopicDraft {
	const saved = savedDraft(topic);
	const kept = drafts.get(keyOf(topic));
	if (kept && sameFields(kept.base, saved)) return kept.draft;
	drafts.delete(keyOf(topic));
	return saved;
}

/** Keeps `draft`, started from the saved fields `base`, for the next open,
    or forgets it when it changes nothing. */
export function keepDraft(
	topic: Topic | undefined,
	base: TopicDraft,
	draft: TopicDraft,
) {
	if (!sameFields(draft, base) || draft.marks.size > 0)
		drafts.set(keyOf(topic), { base, draft });
	else drafts.delete(keyOf(topic));
}

/** Forgets the draft of `topic`: saved, deleted or cancelled. */
export function dropDraft(topic?: Topic) {
	drafts.delete(keyOf(topic));
}
