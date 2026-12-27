// SPDX-License-Identifier: AGPL-3.0-only

import { useEffect, useMemo, useRef } from "react";
import type { ArticleTranslation, Item } from "../../lib/apiTypes";
import { IS_DEMO } from "../../lib/demo";
import { t } from "../../lib/i18n";
import { languageName } from "../summary/summary";
import {
	offersTranslation,
	shownTranslation,
	writtenSoFar,
} from "../translation/translation";
import type { useTranslate } from "../translation/useTranslate";
import type { TranslationMenu } from "./ArticleToolbar";

/** The article with the translation shown, or the one being written, in
    place of its title, text and language; as it is without one. */
export function useShownItem(
	item: Item | undefined,
	translate: ReturnType<typeof useTranslate>,
): Item | undefined {
	const { run, parts, target, chosen } = translate;
	const writing = run?.status === "streaming" ? run.text : null;
	return useMemo(() => {
		if (!item) return item;
		if (writing !== null && target) {
			// The original, in its language, until the first part is written.
			const text = writtenSoFar(parts, writing);
			return text
				? {
						...item,
						title: parts[0]?.title ?? item.title,
						text,
						lang: target.tag,
					}
				: item;
		}
		const shown =
			run?.status === "streaming"
				? null
				: shownTranslation(item.translations, chosen);
		return shown
			? { ...item, title: shown.title, text: shown.text, lang: shown.lang }
			: item;
	}, [item, run, writing, parts, target, chosen]);
}

/** Announces a translation's start and, once written and shown, its end,
    as its notice says them: once each, as the notice changes too often to
    be a live region. A failure's notice is an alert of its own. `lang` is
    the original's. */
export function useAnnounceTranslation(
	translate: ReturnType<typeof useTranslate>,
	lang: string | null,
	announce: (text: string) => void,
) {
	const { target, chosen } = translate;
	const isWriting = translate.run?.status === "streaming";
	const wasWriting = useRef(false);
	useEffect(() => {
		const was = wasWriting.current;
		wasWriting.current = isWriting;
		if (!target || was === isWriting) return;
		const named = (tag: string) =>
			languageName(tag, document.documentElement.lang);
		if (isWriting) {
			announce(t("translation.writing", { language: named(target.tag) }));
		} else if (chosen === target.tag) {
			announce(
				lang
					? t("translation.from", { language: named(lang) })
					: t("translation.to", { language: named(target.tag) }),
			);
		}
	}, [isWriting, target, chosen, lang, announce]);
}

/** The ⋯ menu's first translation item: Show original while a translation
    shows, Show translation when one is hidden, else Translate to the AI
    output language when the article is in another. */
export function translationToggle(
	item: Item,
	shown: ArticleTranslation | null,
	outputLang: string | undefined,
	translate: ReturnType<typeof useTranslate>,
): Omit<TranslationMenu, "onPick"> {
	if (shown) {
		return {
			label: t("reader.showOriginal"),
			onToggle: () => translate.choose(null),
		};
	}
	if (item.translations.length > 0) {
		return {
			label: t("reader.showTranslation"),
			onToggle: () => translate.choose(undefined),
		};
	}
	if (!outputLang || !offersTranslation(item, outputLang)) {
		return { label: "", onToggle: undefined };
	}
	return {
		label: t("reader.translateInto", {
			language: languageName(outputLang, document.documentElement.lang),
		}),
		isDisabled: IS_DEMO,
		onToggle: () => translate.start({ language: null, tag: outputLang }),
	};
}
