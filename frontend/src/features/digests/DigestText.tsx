import { useEffect, useId, useMemo, useState } from "react";
import { useLocale } from "react-aria-components";
import type { Digest, DigestTheme, ItemRow } from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";
import { articleTime, timeAgo } from "../../lib/time";
import { IconButton } from "../../ui/IconButton";
import { EllipsisIcon } from "../../ui/icons/icons";
import { Link } from "../../ui/Link";
import { Menu, MenuItem, MenuTrigger } from "../../ui/Menu";
import list from "../list/ItemList.module.css";
import { RenderedMarkdown } from "../reader/RenderedMarkdown";
import { loadMarkdown, markdownModule } from "../reader/reader";
import { SourceIcon } from "../sources/SourceIcon";
import { useSourceName, useSources } from "../sources/useSources";
import { useStatus } from "../status/useStatus";
import styles from "./Digests.module.css";
import {
	type DigestHeadline,
	type DigestPart,
	digestParts,
	grouped,
	isBrief,
} from "./sections";

export type ThemeAction = "read" | "deeper";

/** A digest's text (product §8): its opening, then each story as a row
    whose footer the app writes, its source and time and a link to read the
    article, then the headlines only; in a themed digest, each theme's under
    its name and ⋯ (`onTheme`), then Other stories. `listen` names the text
    for Listen. */
export function DigestText({
	digest,
	listen,
	onTheme,
}: {
	digest: Digest;
	listen: string;
	onTheme?: (theme: DigestTheme, action: ThemeAction) => void;
}) {
	const rows = useMemo(
		() => new Map(digest.stories.map((row) => [row.id, row])),
		[digest.stories],
	);
	const { intro, groups } = useMemo(() => {
		const { parts, headlines } = digestParts(digest.text, new Set(rows.keys()));
		return grouped(parts, headlines, digest.themes);
	}, [digest.text, digest.themes, rows]);
	// A section left as written links to any of its articles.
	const items = useMemo(() => new Set(digest.items), [digest.items]);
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
			<Parts parts={intro} rows={rows} markdown={markdown} />
			{groups.map((group) =>
				group.theme === null && digest.themes.length === 0 ? (
					<Stories
						key="all"
						parts={group.parts}
						headlines={group.headlines}
						rows={rows}
						markdown={markdown}
					/>
				) : (
					<ThemeSection
						key={group.theme?.number ?? "other"}
						theme={group.theme}
						count={group.parts.length + group.headlines.length}
						onTheme={onTheme}
					>
						<Stories
							parts={group.parts}
							headlines={group.headlines}
							rows={rows}
							markdown={markdown}
						/>
					</ThemeSection>
				),
			)}
		</div>
	);
}

type Rows = ReadonlyMap<number, ItemRow>;
type Markdown = (text: string) => React.ReactNode;

/** A theme's name and count over its stories, with its ⋯; Other stories'
    without. */
function ThemeSection({
	theme,
	count,
	onTheme,
	children,
}: {
	theme: DigestTheme | null;
	count: number;
	onTheme?: (theme: DigestTheme, action: ThemeAction) => void;
	children: React.ReactNode;
}) {
	const title = useId();
	const name = theme?.name ?? t("digests.otherStories");
	return (
		<section aria-labelledby={title} className={styles.theme}>
			<div className={styles.themeHead}>
				<h2 id={title} dir="auto">
					{name}
				</h2>
				<span className={styles.themeCount}>
					{plural("digests.themeCount", count)}
				</span>
				{theme && onTheme && (
					<MenuTrigger>
						<IconButton
							label={t("digests.themeMore", { name })}
							icon={<EllipsisIcon />}
						/>
						<Menu onAction={(key) => onTheme(theme, key as ThemeAction)}>
							<MenuItem id="read">{t("digests.markThemeRead")}</MenuItem>
							<MenuItem id="deeper">{t("digests.digDeeper")}</MenuItem>
						</Menu>
					</MenuTrigger>
				)}
			</div>
			{children}
		</section>
	);
}

/** Stories as rows, then their headlines. */
function Stories({
	parts,
	headlines,
	rows,
	markdown,
}: {
	parts: readonly DigestPart[];
	headlines: readonly DigestHeadline[];
	rows: Rows;
	markdown: Markdown;
}) {
	const headlinesTitle = useId();
	return (
		<>
			<Parts parts={parts} rows={rows} markdown={markdown} />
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
		</>
	);
}

/** Each story as a row with its footer; a part left as written, as is. */
function Parts({
	parts,
	rows,
	markdown,
}: {
	parts: readonly DigestPart[];
	rows: Rows;
	markdown: Markdown;
}) {
	return parts.map((part, index) => {
		const row = part.kind === "story" ? rows.get(part.id) : undefined;
		return row ? (
			<article
				// The parts of a digest never change.
				// biome-ignore lint/suspicious/noArrayIndexKey: see above
				key={index}
				aria-label={heading(part.markdown)}
				className={row.read ? `${styles.story} ${styles.read}` : styles.story}
			>
				{markdown(part.markdown)}
				<StoryFooter row={row} />
			</article>
		) : (
			// biome-ignore lint/suspicious/noArrayIndexKey: as above
			<div key={index}>{markdown(part.markdown)}</div>
		);
	});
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
