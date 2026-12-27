// SPDX-License-Identifier: AGPL-3.0-only

import { type ReactNode, type RefObject, useRef } from "react";
import { useLocale } from "react-aria-components";
import { routeUrl } from "../../app/router";
import type { TrendRow } from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";
import { useShortcut } from "../../lib/shortcuts";
import { timeAgo } from "../../lib/time";
import { LinkButton } from "../../ui/Button";
import { Link } from "../../ui/Link";
import list from "../list/ItemList.module.css";
import type { PageHeader } from "../settings/SettingsPage";
import { useStatus } from "../status/useStatus";
import styles from "./Trending.module.css";
import { useTrends } from "./trends";

export type TrendingPageProps = {
	header: PageHeader;
	backToTop: ReactNode;
	/** The list pane's look, as every list's (product §5, Layout). */
	className?: string;
};

/** Trending (product §5): what several sources cover much more than usual,
    each trend opening its list. A list like the others: `j` and `k` move
    along the trends, Enter or `o` opens one. */
export function TrendingPage({
	header,
	backToTop,
	className,
}: TrendingPageProps) {
	const trends = useTrends();
	const rows = useRef<HTMLUListElement>(null);
	useTrendKeys(rows);
	const timeZone = useStatus().data?.time_zone ?? "UTC";
	const { locale } = useLocale();
	const now = Date.now();
	const isNotReady = !trends.isError && trends.data?.ready === false;
	const empty = trends.isError
		? trends.error.message
		: isNotReady
			? t("trending.notReady")
			: trends.data?.trends.length === 0
				? t("trending.empty")
				: null;
	return (
		<section className={className} aria-label={t("view.trending")}>
			{header()}
			<div>
				{!!trends.data?.trends.length && (
					<ul ref={rows} className={list.items}>
						{trends.data.trends.map((trend) => (
							<TrendLink
								key={trend.id}
								trend={trend}
								meta={meta(trend, now, timeZone, locale)}
							/>
						))}
					</ul>
				)}
				{empty && (
					<div className={list.empty}>
						<p>{empty}</p>
						{isNotReady && (
							<LinkButton href={routeUrl({ view: "system" })}>
								{t("trending.systemPage")}
							</LinkButton>
						)}
					</div>
				)}
			</div>
			{backToTop}
		</section>
	);
}

/** `j` and `k` move the focus to the next and previous trend (the first or
    last from outside the rows); `o` opens the focused one, or the first. */
function useTrendKeys(rows: RefObject<HTMLUListElement | null>) {
	const step = (by: 1 | -1) => {
		const links = [...(rows.current?.querySelectorAll("a") ?? [])];
		if (links.length === 0) return false;
		const at = links.indexOf(document.activeElement as HTMLAnchorElement);
		const next = at === -1 ? (by === 1 ? 0 : links.length - 1) : at + by;
		const link = links[Math.min(Math.max(next, 0), links.length - 1)];
		link?.focus();
		link?.scrollIntoView({ block: "nearest" });
	};
	useShortcut("next", () => step(1));
	useShortcut("previous", () => step(-1));
	useShortcut("open", () => {
		const links = rows.current?.querySelectorAll("a");
		const focused = rows.current?.contains(document.activeElement)
			? (document.activeElement as HTMLElement)
			: links?.[0];
		if (!focused) return false;
		focused.click();
	});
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
