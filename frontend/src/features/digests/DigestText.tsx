// SPDX-License-Identifier: AGPL-3.0-only

import {
	useEffect,
	useId,
	useLayoutEffect,
	useMemo,
	useRef,
	useState,
} from "react";
import { useLocale } from "react-aria-components";
import type { Digest, DigestTheme, ItemRow } from "../../lib/apiTypes";
import { IS_DEMO } from "../../lib/demo";
import { plural, t } from "../../lib/i18n";
import { timeAgo } from "../../lib/time";
import { Card, CardHeader, CardTitle } from "../../ui/Card";
import { IconButton } from "../../ui/IconButton";
import { CheckCheckIcon, SparklesIcon, TagIcon } from "../../ui/icons/icons";
import { Link } from "../../ui/Link";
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

/** A digest's text (product §8): one AI card, its header (AI digest), its
    opening with the app's `note` under it (the date, the count, the model)
    and its `audio`; then each theme's card, its name and, while one of its
    stories is unread, Mark as read (`onMarkTheme`), then Other stories', or one
    card of stories without themes. Each story is a row whose footer the app
    writes, its source and time and a link to read the article; the
    headlines only follow. `listen` names the text for Listen. */
export function DigestText({
	digest,
	listen,
	note,
	audio,
	onMarkTheme,
}: {
	digest: Digest;
	listen: string;
	note: React.ReactNode;
	audio?: React.ReactNode;
	onMarkTheme?: (theme: DigestTheme) => void;
}) {
	const head = useId();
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
			className={styles.digest}
			data-listen={isRendered ? listen : undefined}
			lang={digest.lang}
		>
			{/* The whole digest is a model's: its card has the accent rule. */}
			<Card ai as="section" aria-labelledby={head}>
				<div data-unspoken="">
					<CardHeader
						icon={<SparklesIcon />}
						title={
							<CardTitle as="h3" id={head}>
								{t("digests.ai")}
							</CardTitle>
						}
					/>
				</div>
				<div className={styles.opening}>
					{intro.length > 0 && (
						<Parts parts={intro} rows={rows} markdown={markdown} />
					)}
					{/* Written by the app, which wraps rather than cut it. */}
					<p className={styles.note} data-unspoken="">
						{note}
					</p>
				</div>
				{/* Written by the app: never read aloud. */}
				<div data-unspoken="">{audio}</div>
			</Card>
			{groups.map((group) =>
				group.theme === null && digest.themes.length === 0 ? (
					<Card key="all" className={styles.stories}>
						<Stories
							parts={group.parts}
							headlines={group.headlines}
							rows={rows}
							markdown={markdown}
						/>
					</Card>
				) : (
					<ThemeSection
						key={group.theme?.number ?? "other"}
						theme={group.theme}
						count={group.parts.length + group.headlines.length}
						isUnread={
							group.theme?.items.some((id) => rows.get(id)?.read === false) ??
							false
						}
						onMarkTheme={onMarkTheme}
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

/** A theme's card: its name and count over its stories, with Mark as read
    while one of them is unread; Other stories' without. Once the button
    pressed goes, the focus goes to the theme's name. */
function ThemeSection({
	theme,
	count,
	isUnread,
	onMarkTheme,
	children,
}: {
	theme: DigestTheme | null;
	count: number;
	isUnread: boolean;
	onMarkTheme?: (theme: DigestTheme) => void;
	children: React.ReactNode;
}) {
	const title = useId();
	const name = theme?.name ?? t("digests.otherStories");
	const pressed = useRef(false);
	useLayoutEffect(() => {
		if (isUnread || !pressed.current) return;
		pressed.current = false;
		document.getElementById(title)?.focus();
	}, [isUnread, title]);
	return (
		<Card as="section" aria-labelledby={title} className={styles.stories}>
			<CardHeader
				icon={<TagIcon />}
				title={
					<CardTitle as="h3" id={title} tabIndex={-1}>
						<span dir="auto">{name}</span>
					</CardTitle>
				}
				isDetailsWhole
				details={
					<span data-unspoken="">{plural("digests.themeCount", count)}</span>
				}
				actions={
					theme &&
					onMarkTheme &&
					isUnread && (
						<IconButton
							label={t("digests.markThemeRead", { name })}
							tooltip={t("reader.markRead")}
							icon={<CheckCheckIcon />}
							isDisabled={IS_DEMO}
							onPress={() => {
								pressed.current = true;
								onMarkTheme(theme);
							}}
						/>
					)
				}
			/>
			{children}
		</Card>
	);
}

/** Stories as rows on the page's background, then their headlines. */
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
		<div className={styles.rows}>
			<Parts parts={parts} rows={rows} markdown={markdown} />
			{headlines.length > 0 && (
				<section aria-labelledby={headlinesTitle} className={styles.headlines}>
					<h4 id={headlinesTitle}>{t("digests.headlinesTitle")}</h4>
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
			<time dateTime={row.listed_at}>
				{timeAgo(row.listed_at, Date.now(), timeZone, locale)}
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
