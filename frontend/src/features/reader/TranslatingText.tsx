// SPDX-License-Identifier: AGPL-3.0-only

import type { Item } from "../../lib/apiTypes";
import { writingDirection } from "../translation/translation";
import type { useTranslate } from "../translation/useTranslate";
import { ArticleBody, type Dir } from "./ArticleBody";
import styles from "./Reader.module.css";

/** The article while its translation is written, in place (product §6,
    Translation): the runs written so far, each fading in as it comes, the
    one being written, then the original's rest, muted, in its language. A
    run keeps its element from its first words to its stored text, so it
    fades in once. */
export function TranslatingText({
	translate,
	sources,
	tag,
	original,
	players,
}: {
	translate: ReturnType<typeof useTranslate>;
	sources: string[];
	tag: string;
	original: Item;
	players: string;
}) {
	const { parts, run } = translate;
	const writing = run?.status === "streaming" ? run.text : "";
	// The first run's deltas start with the title, which shows above.
	const current =
		parts.length > 0 ? writing : writing.replace(/^# [^\n]*\n?/, "");
	const runs = [
		...parts.map((part) => part.text),
		...(current.trim() ? [current] : []),
	];
	const rest = sources.slice(runs.length).join("\n");
	const body = (markdown: string, lang: string | undefined, dir: Dir) => (
		<ArticleBody
			markdown={markdown}
			url={original.url}
			itemId={original.id}
			title={original.title}
			players={players}
			media={original.media}
			lang={lang}
			dir={dir}
		/>
	);
	const dir = writingDirection(tag);
	return (
		<div className={styles.translating}>
			{runs.map((text, index) => (
				// biome-ignore lint/suspicious/noArrayIndexKey: a run's place is its identity.
				<div key={index} className={styles.arriving}>
					{body(text, tag, dir)}
				</div>
			))}
			{rest && (
				<div className={styles.pending}>
					{body(rest, original.lang ?? undefined, "auto")}
				</div>
			)}
		</div>
	);
}
