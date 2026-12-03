import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import type {
	ArticleTranslation,
	Item,
	OutputLanguage,
} from "../../lib/apiTypes";
import { useChatStream } from "../../lib/useChatStream";
import { itemKey } from "../list/items";
import type { SummarySize } from "../summary/useSummarize";
import type { Part } from "./translation";

/** What is being translated: the language asked, none for the AI output
    language, and its tag as the reader shows it. */
export type Target = { language: OutputLanguage | null; tag: string };

/** Translate (architecture §11.10): streams the article's translation into
    `target`, run by run, and puts the stored one in the article once it
    ends. Pressed again while it streams, it does nothing; leaving the
    article stops it and the server keeps nothing. A long one asks first:
    `asking` holds its size until `confirm` runs it or `cancel` drops it.
    A failed run hides no stored translation, and choosing one ends it.
    `chosen` is the translation shown: a tag, `null` for the original, or
    undefined for the newest. */
export function useTranslate(id: number) {
	const queryClient = useQueryClient();
	const stream = useChatStream();
	const [parts, setParts] = useState<Part[]>([]);
	const [target, setTarget] = useState<Target | null>(null);
	const [asking, setAsking] = useState<SummarySize | null>(null);
	const [chosen, setChosen] = useState<string | null | undefined>();
	const { start: startStream, clear, isStreaming } = stream;

	const run = useCallback(
		(next: Target, confirmed: boolean) => {
			if (isStreaming) return;
			setTarget(next);
			setAsking(null);
			setParts([]);
			startStream(`/api/items/${id}/translation`, {
				body: {
					...(next.language && { language: next.language }),
					...(confirmed && { confirmed }),
				},
				onConfirm: (data) => setAsking(data as SummarySize),
				onPart: (data) => setParts((shown) => [...shown, data as Part]),
				onDone: (data) => {
					const { translation } = data as { translation: ArticleTranslation };
					queryClient.setQueryData<Item>(
						itemKey(id),
						(item) =>
							item && {
								...item,
								translations: [
									translation,
									...item.translations.filter(
										(each) => each.lang !== translation.lang,
									),
								],
							},
					);
					setChosen(translation.lang);
				},
				onEnd: () => setParts([]),
			});
		},
		[id, queryClient, startStream, isStreaming],
	);
	const start = useCallback((next: Target) => run(next, false), [run]);
	const confirm = useCallback(() => {
		if (target) run(target, true);
	}, [run, target]);
	const cancel = useCallback(() => setAsking(null), []);
	// Choosing what to show ends a failure's message.
	const choose = useCallback(
		(next: string | null | undefined) => {
			clear();
			setChosen(next);
		},
		[clear],
	);

	return {
		run: stream.run,
		parts,
		target,
		asking,
		chosen,
		choose,
		start,
		confirm,
		cancel,
	};
}
