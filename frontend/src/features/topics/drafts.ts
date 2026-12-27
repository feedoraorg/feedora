// SPDX-License-Identifier: AGPL-3.0-only

import type { Topic, TopicSuggestion } from "../../lib/apiTypes";
import type { Marks } from "./TopicPreview";

/** What the topic editor holds: its fields and the preview rows marked. */
export type TopicDraft = {
	name: string;
	description: string;
	keywords: string;
	marks: Marks;
};

/** What the editor opens on: a topic, a suggestion to review, or nothing for
    New topic. */
export type DraftSubject = Topic | TopicSuggestion | undefined;

/** The unsaved work of a topic editor closed by Escape, Back or a click
    outside, by topic id ("new" for New topic, "suggestion:N" for a
    suggestion), until the editor opens again, with the saved fields it
    started from. In memory: a reload drops it. */
const drafts = new Map<
	number | string,
	{ base: TopicDraft; draft: TopicDraft }
>();

const isSuggestion = (subject: DraftSubject): subject is TopicSuggestion =>
	subject !== undefined && "examples" in subject;

const keyOf = (subject: DraftSubject) =>
	isSuggestion(subject) ? `suggestion:${subject.id}` : (subject?.id ?? "new");

const sameFields = (a: TopicDraft, b: TopicDraft) =>
	a.name === b.name &&
	a.description === b.description &&
	a.keywords === b.keywords;

const sameMarks = (a: Marks, b: Marks) =>
	a.size === b.size && [...a].every(([id, mark]) => b.get(id) === mark);

/** The fields of a topic as saved, a suggestion's with its articles marked,
    or empty for a new one. */
export function savedDraft(subject?: DraftSubject): TopicDraft {
	return {
		name: subject?.name ?? "",
		description: subject?.description ?? "",
		keywords: subject?.keywords ?? "",
		marks: new Map(
			isSuggestion(subject)
				? subject.examples.map((e) => [e.item_id, e.belongs])
				: [],
		),
	};
}

/** The draft kept for `subject`, else its saved fields. A draft started from
    fields saved differently since (in another tab, or a topic deleted whose
    id came back) is dropped: restoring it would undo that change. */
export function openDraft(subject?: DraftSubject): TopicDraft {
	const saved = savedDraft(subject);
	const kept = drafts.get(keyOf(subject));
	// A suggestion reviewed again with other ticks on its card starts over.
	if (
		kept &&
		sameFields(kept.base, saved) &&
		sameMarks(kept.base.marks, saved.marks)
	)
		return kept.draft;
	drafts.delete(keyOf(subject));
	return saved;
}

/** Keeps `draft`, started from the saved fields `base`, for the next open,
    or forgets it when it changes nothing. */
export function keepDraft(
	subject: DraftSubject,
	base: TopicDraft,
	draft: TopicDraft,
) {
	if (!sameFields(draft, base) || !sameMarks(draft.marks, base.marks))
		drafts.set(keyOf(subject), { base, draft });
	else drafts.delete(keyOf(subject));
}

/** Forgets the draft of `subject`: saved, deleted or cancelled. */
export function dropDraft(subject?: DraftSubject) {
	drafts.delete(keyOf(subject));
}
