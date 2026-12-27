// SPDX-License-Identifier: AGPL-3.0-only

import type { DigestRow } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { useCategories } from "../categories/categories";
import { useSavedSearches } from "../search/savedSearches";
import { sourceName } from "../sources/sources";
import { useSources } from "../sources/useSources";
import { useTopics } from "../topics/topics";
import { type FormChoice, PICKED, STREAM, TODAY } from "./digests";

/** The From choices, in the sidebar's order and under its headings
    (product §8), each with its name. */
export function useChoices() {
	const saved = useSavedSearches().data;
	const topics = useTopics().data;
	const sources = useSources().data;
	const categories = useCategories().data;
	const groups = [
		{
			view: "saved",
			label: t("sidebar.savedSearches"),
			names: saved?.map((s) => [s.id, s.name] as const),
		},
		{
			view: "topic",
			label: t("sidebar.topics"),
			names: topics?.map((s) => [s.id, s.name] as const),
		},
		{
			view: "category",
			label: t("digests.categories"),
			names: categories?.map((c) => [c.id, c.name] as const),
		},
		{
			view: "source",
			label: t("sidebar.sources"),
			names: sources?.map((s) => [s.id, sourceName(s)] as const),
		},
	] as const;
	return {
		groups: groups.map(({ view, label, names = [] }) => ({
			id: `${view}s`,
			label,
			view,
			options: names.map(([id, name]) => ({
				id: `${view}:${id}`,
				label: name,
			})),
		})),
		// Whether each group has loaded, so a gone choice can be told apart.
		isLoaded: (view: FormChoice["view"]) =>
			view === "stream" ||
			view === "today" ||
			groups.some((g) => g.view === view && g.names),
	};
}

export function choiceKey({ view, id }: FormChoice): string {
	return id === null ? view : `${view}:${id}`;
}

export function choiceOf(key: string): FormChoice {
	const [view, id] = key.split(":");
	if (id === undefined)
		return view === "picked" ? PICKED : view === "today" ? TODAY : STREAM;
	return { view: view as FormChoice["view"], id: Number(id) };
}

/** The scope a digest being written covers, named as its row will be. */
export function useScope(choice: FormChoice): Pick<DigestRow, "scope"> {
	const key = choiceKey(choice);
	const name =
		useChoices()
			.groups.flatMap((g) => g.options)
			.find((o) => o.id === key)?.label ?? "";
	return { scope: { view: choice.view, id: choice.id, name } };
}
