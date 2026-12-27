// SPDX-License-Identifier: AGPL-3.0-only

import { memo, useRef } from "react";
import { useLocale } from "react-aria-components";
import type { ItemRow as Row, SearchRow } from "../../lib/apiTypes";
import { useCjkFont } from "../../lib/cjkFonts";
import { plural, t } from "../../lib/i18n";
import { timeAgo } from "../../lib/time";
import { CheckIcon, StarIcon } from "../../ui/icons/icons";
import { Link } from "../../ui/Link";
import { snippetNodes } from "../search/snippet";
import { useSourceName } from "../sources/useSources";
import styles from "./ItemList.module.css";
import { type SwipeAction, useSwipe } from "./swipe";

export type ItemRowProps = {
	/** A search result also shows its snippet. */
	item: Row | SearchRow;
	href: string;
	isCurrent: boolean;
	/** The article just closed (product §5, Back to the list): its row keeps
	    the selected background, so the eye finds it again. */
	isLast?: boolean;
	/** The time the relative times count from, and the app's time zone. */
	now: number;
	timeZone: string;
	/** What a touch swipe does to the article (features/list/swipe.ts). */
	onSwipe?: (id: number, action: SwipeAction) => void;
	/** Whether a starred row shows its star: not in Starred, where every
	    row is starred. */
	showsStar?: boolean;
	/** Whether the row shows the article's picture, when Feedora keeps one
	    (Article pictures, comfortable rows). */
	showsPicture?: boolean;
};

/** One article of the list. Memoized: patching an article re-renders only
    its row. */
export const ItemRow = memo(function ItemRow({
	item,
	href,
	isCurrent,
	isLast = false,
	now,
	timeZone,
	onSwipe,
	showsStar = true,
	showsPicture = false,
}: ItemRowProps) {
	const { locale } = useLocale();
	const [source] = item.sources;
	const nameOf = useSourceName();
	// Its other sources and its story's other articles, as the reader names.
	const more = item.sources.length - 1 + item.story_others;
	const row = useRef<HTMLLIElement>(null);
	useSwipe(row, onSwipe && ((action) => onSwipe(item.id, action)));
	const picture = showsPicture ? item.picture : null;
	const cjk = useCjkFont(
		"snippet" in item
			? `${item.title} ${item.snippet.map((s) => s.text).join("")}`
			: item.title,
	);
	return (
		<li
			ref={row}
			className={styles.row}
			data-id={item.id}
			data-cjk={cjk}
			data-last={isLast || undefined}
		>
			{/* Under the row, shown as a swipe moves it aside. Assistive tech
			    has the reader's buttons and the shortcuts instead. */}
			<span className={styles.reveal} aria-hidden="true">
				<span className={styles.revealRead}>
					<CheckIcon />
				</span>
				<span className={styles.revealStar}>
					<StarIcon />
				</span>
			</span>
			<Link
				href={href}
				isCurrent={isCurrent}
				className={[
					styles.link,
					item.read && styles.read,
					picture && styles.withPicture,
				]
					.filter(Boolean)
					.join(" ")}
			>
				{!item.read && (
					<span
						role="img"
						aria-label={t("list.unread")}
						className={styles.dot}
					/>
				)}
				<span className={styles.title} dir="auto">
					{item.title}
				</span>
				{"snippet" in item && item.snippet.length > 0 && (
					<span className={styles.snippet} dir="auto">
						{snippetNodes(item.snippet)}
					</span>
				)}
				<span className={styles.meta}>
					{source && (
						<span className={styles.source} dir="auto">
							{nameOf(source)}
						</span>
					)}
					{more > 0 && <span>{plural("list.more", more)}</span>}
					<time dateTime={item.listed_at}>
						{timeAgo(item.listed_at, now, timeZone, locale)}
					</time>
					{item.label && (
						<span className={styles.label}>
							{t(`list.label.${item.label}`)}
						</span>
					)}
					{showsStar && item.starred && (
						<span
							role="img"
							aria-label={t("list.starred")}
							className={styles.star}
						>
							<StarIcon />
						</span>
					)}
				</span>
				{picture && (
					// The title names the article: the picture adds nothing to read.
					<img
						className={styles.picture}
						src={picture}
						alt=""
						width={96}
						height={64}
						loading="lazy"
						decoding="async"
					/>
				)}
			</Link>
		</li>
	);
});
