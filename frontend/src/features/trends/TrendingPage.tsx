import { useLocale } from "react-aria-components";
import { routeUrl } from "../../app/router";
import type { TrendRow } from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";
import { timeAgo } from "../../lib/time";
import { Link } from "../../ui/Link";
import list from "../list/ItemList.module.css";
import type { PageHeader } from "../settings/SettingsPage";
import { useStatus } from "../status/useStatus";
import styles from "./Trending.module.css";
import { useTrends } from "./trends";

/** Trending (product §5): what several sources cover much more than usual,
    each trend opening its list. */
export function TrendingPage({ header }: { header: PageHeader }) {
	const trends = useTrends();
	const timeZone = useStatus().data?.time_zone ?? "UTC";
	const { locale } = useLocale();
	const now = Date.now();
	const empty = trends.isError
		? trends.error.message
		: trends.data && !trends.data.ready
			? t("trending.notReady")
			: trends.data?.trends.length === 0
				? t("trending.empty")
				: null;
	return (
		<>
			{header()}
			<div className={styles.body}>
				{!!trends.data?.trends.length && (
					<ul className={list.items}>
						{trends.data.trends.map((trend) => (
							<TrendLink
								key={trend.id}
								trend={trend}
								meta={meta(trend, now, timeZone, locale)}
							/>
						))}
					</ul>
				)}
				{empty && <p className={list.empty}>{empty}</p>}
			</div>
		</>
	);
}

function TrendLink({ trend, meta }: { trend: TrendRow; meta: string }) {
	return (
		<li className={list.row}>
			<Link
				href={routeUrl({ view: "trend", id: trend.id, itemId: null })}
				className={trend.unread ? list.link : `${list.link} ${list.read}`}
			>
				{trend.unread && (
					<span role="img" aria-label={t("list.unread")} className={list.dot} />
				)}
				<span className={list.title} dir="auto">
					{trend.name}
				</span>
				<span className={list.meta}>
					{meta}
					{trend.new && <span className={styles.new}>{t("trending.new")}</span>}
				</span>
			</Link>
		</li>
	);
}

/** "6 articles · 4 sources · 3 hr", the time as rows show it. */
function meta(
	trend: TrendRow,
	now: number,
	timeZone: string,
	locale: string,
): string {
	const parts = [
		plural("trending.articles", trend.articles),
		plural("trending.sources", trend.sources),
	];
	if (trend.first_listed_at)
		parts.push(timeAgo(trend.first_listed_at, now, timeZone, locale));
	return parts.join(" · ");
}
