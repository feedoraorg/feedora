import { useEffect, useId, useMemo, useState } from "react";
import { useLocale } from "react-aria-components";
import type { Digest, ItemRow } from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";
import { articleTime, timeAgo } from "../../lib/time";
import { Link } from "../../ui/Link";
import list from "../list/ItemList.module.css";
import { RenderedMarkdown } from "../reader/RenderedMarkdown";
import { loadMarkdown, markdownModule } from "../reader/reader";
import { SourceIcon } from "../sources/SourceIcon";
import { useSourceName, useSources } from "../sources/useSources";
import { useStatus } from "../status/useStatus";
import styles from "./Digests.module.css";
import { digestParts, isBrief } from "./sections";

/** A digest's text (product §8): its opening, then each story as a row
    whose footer the app writes, its source and time and a link to read the
    article, then the headlines only. `listen` names the text for Listen. */
export function DigestText({
	digest,
	listen,
}: {
	digest: Digest;
	listen: string;
}) {
	const rows = useMemo(
		() => new Map(digest.stories.map((row) => [row.id, row])),
		[digest.stories],
	);
	const { parts, headlines } = useMemo(
		() => digestParts(digest.text, new Set(rows.keys())),
		[digest.text, rows],
	);
	// A section left as written links to any of its articles.
	const items = useMemo(() => new Set(digest.items), [digest.items]);
	const headlinesTitle = useId();
	// Listen reads the text once it's rendered, not its Markdown.
	const [isRendered, setRendered] = useState(() => !!markdownModule());
	useEffect(() => {
		if (isRendered) return;
		let current = true;
		loadMarkdown().then(
			() => current && setRendered(true),
			() => {},
		);
		return () => {
			current = false;
		};
	}, [isRendered]);
	const markdown = (text: string) => (
		<RenderedMarkdown markdown={text} url="" lang={digest.lang} items={items} />
	);
	return (
		<div
			className={styles.text}
			data-listen={isRendered ? listen : undefined}
			lang={digest.lang}
		>
			{parts.map((part, index) => {
				const row = part.kind === "story" ? rows.get(part.id) : undefined;
				return row ? (
					<article
						// The parts of a digest never change.
						// biome-ignore lint/suspicious/noArrayIndexKey: see above
						key={index}
						aria-label={heading(part.markdown)}
						className={
							row.read ? `${styles.story} ${styles.read}` : styles.story
						}
					>
						{markdown(part.markdown)}
						<StoryFooter row={row} />
					</article>
				) : (
					// biome-ignore lint/suspicious/noArrayIndexKey: as above
					<div key={index}>{markdown(part.markdown)}</div>
				);
			})}
			{headlines.length > 0 && (
				<section aria-labelledby={headlinesTitle} className={styles.headlines}>
					<h3 id={headlinesTitle}>{t("digests.headlinesTitle")}</h3>
					<ul>
						{headlines.map(({ title, id }) => {
							const row = rows.get(id);
							return (
								<li key={id}>
									<Link
										href={`/item/${id}`}
										className={row?.read ? styles.read : undefined}
									>
										{row && !row.read && (
											<span
												role="img"
												aria-label={t("list.unread")}
												className={list.dot}
											/>
										)}
										{/* The article's own title: a long list mixes up the
										    model's (architecture §12). */}
										<span dir="auto">{row?.title || title}</span>
									</Link>
									{row && isBrief(title, row.title) && (
										<p dir="auto" className={styles.brief}>
											{title}
										</p>
									)}
									{row && <Source row={row} />}
								</li>
							);
						})}
					</ul>
				</section>
			)}
		</div>
	);
}

/** A story's heading, as plain text, to name its row. */
function heading(markdown: string): string | undefined {
	return markdown
		.match(/^##\s+(.+)/)?.[1]
		?.replace(/(\*\*|__|\*|`)/g, "")
		.trim();
}

/** Written by the app, not the model: never read aloud. */
function StoryFooter({ row }: { row: ItemRow }) {
	const { locale } = useLocale();
	const timeZone = useStatus().data?.time_zone ?? "UTC";
	// Its other sources and its story's other articles, as the list counts.
	const more = row.sources.length - 1 + row.story_others;
	return (
		<p className={styles.footer} data-unspoken="">
			<Source row={row} />
			<time dateTime={articleTime(row)}>
				{timeAgo(articleTime(row), Date.now(), timeZone, locale)}
			</time>
			{more > 0 && <span>{plural("list.more", more)}</span>}
			<Link href={`/item/${row.id}`} className={styles.readArticle}>
				{t("digests.readArticle")}
			</Link>
		</p>
	);
}

function Source({ row }: { row: ItemRow }) {
	const [first] = row.sources;
	const nameOf = useSourceName();
	const source = useSources().data?.find((s) => s.id === first?.id);
	if (!first) return null;
	return (
		<span className={styles.source} data-unspoken="">
			<SourceIcon kind={source?.kind ?? "rss"} src={source?.icon_url ?? null} />
			<span dir="auto">{nameOf(first)}</span>
		</span>
	);
}
