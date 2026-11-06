import { memo } from "react";
import type { ItemRow as Row, SearchRow } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { timeAgo } from "../../lib/time";
import { StarIcon } from "../../ui/icons/icons";
import { Link } from "../../ui/Link";
import { snippetNodes } from "../search/snippet";
import styles from "./ItemList.module.css";

export type ItemRowProps = {
	/** A search result also shows its snippet. */
	item: Row | SearchRow;
	href: string;
	isCurrent: boolean;
	/** The time the relative times count from, and the app's time zone. */
	now: number;
	timeZone: string;
};

/** One article of the list. Memoized: patching an article re-renders only
    its row. */
export const ItemRow = memo(function ItemRow({
	item,
	href,
	isCurrent,
	now,
	timeZone,
}: ItemRowProps) {
	const [source] = item.sources;
	const more = item.sources.length - 1;
	return (
		<li className={styles.row} data-id={item.id}>
			<Link
				href={href}
				isCurrent={isCurrent}
				className={item.read ? `${styles.link} ${styles.read}` : styles.link}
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
							{source.title}
						</span>
					)}
					{more > 0 && (
						<span>
							{t(more === 1 ? "list.moreSource" : "list.moreSources", {
								count: more,
							})}
						</span>
					)}
					<time dateTime={item.first_seen_at}>
						{timeAgo(
							item.first_seen_at,
							now,
							timeZone,
							document.documentElement.lang,
						)}
					</time>
					{item.label && (
						<span className={styles.label}>
							{t(`list.label.${item.label}`)}
						</span>
					)}
					{item.starred && (
						<span
							role="img"
							aria-label={t("list.starred")}
							className={styles.star}
						>
							<StarIcon />
						</span>
					)}
				</span>
			</Link>
		</li>
	);
});
