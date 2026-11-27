import { type ReactNode, useState } from "react";
import { useLocale } from "react-aria-components";
import type { Source, SourceFetches, SourceStats } from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";
import { formatDate } from "../../lib/time";
import { PlainButton } from "../../ui/Button";
import { ShowMore, useShownRows } from "../../ui/ShowMore";
import { Group } from "../settings/Rows";
import { useStatus } from "../status/useStatus";
import card from "../system/System.module.css";
import { useSystem } from "../system/useSystem";
import { SourceDetailsDialog } from "./SourceDetails";
import { SourceIcon } from "./SourceIcon";
import styles from "./SourceList.module.css";
import { statsLine, useSourceStats } from "./sourceStats";
import { sourceName, sourceState } from "./sources";
import { useSources } from "./useSources";

/** Every source, in the sidebar's order (the first 10, then Show more),
    with its last fetch, its articles, its last 30 days and its last error
    (product §7); a name opens the source's details. What comes under the list is shown with it, once the
    sources are known, and each row keeps the place of its lines while they
    load: the list would push the rest down. */
export function SourceList({ children }: { children: ReactNode }) {
	const { locale } = useLocale();
	const sources = useSources();
	const stats = useSourceStats();
	const system = useSystem();
	const timeZone = useStatus().data?.time_zone ?? "UTC";
	const [open, setOpen] = useState<number | null>(null);
	const { shown, more, listRef } = useShownRows();
	if (sources.isPending) return null;
	if (!sources.data) return children;
	const byId = new Map(system.data?.sources.map((f) => [f.id, f]));
	const statsById = new Map(stats.data?.map((s) => [s.id, s]));
	const now = Date.now();
	return (
		<>
			<Group title={t("system.sources")}>
				{sources.data.length === 0 ? (
					<p className={card.item}>{t("system.noSources")}</p>
				) : (
					<ul ref={listRef} className={card.list}>
						{sources.data.slice(0, shown).map((source) => (
							<SourceItem
								key={source.id}
								source={source}
								fetches={byId.get(source.id)}
								stats={statsById.get(source.id)}
								state={sourceState(source, now)}
								isLoading={system.isPending}
								isLoadingStats={stats.isPending}
								timeZone={timeZone}
								locale={locale}
								onOpen={() => setOpen(source.id)}
							/>
						))}
					</ul>
				)}
				{sources.data.length > shown && (
					<ShowMore
						shown={shown}
						total={sources.data.length}
						onPress={() => more(shown)}
					/>
				)}
				{open !== null && (
					<SourceDetailsDialog
						id={open}
						mode="details"
						onModeChange={(mode) => mode ?? setOpen(null)}
					/>
				)}
			</Group>
			{children}
		</>
	);
}

function SourceItem({
	source,
	fetches,
	stats,
	state,
	isLoading,
	isLoadingStats,
	timeZone,
	locale,
	onOpen,
}: {
	source: Source;
	fetches: SourceFetches | undefined;
	stats: SourceStats | undefined;
	state: ReturnType<typeof sourceState>;
	/** The fetches, then the statistics, are still to come: their lines keep
	    their place (the rare "Read as a browser" comes with the fetches). */
	isLoading: boolean;
	isLoadingStats: boolean;
	timeZone: string;
	locale: string;
	onOpen: () => void;
}) {
	// Saved pages is never fetched: it has no fetch to report.
	const lastFetch =
		source.kind === "pages"
			? null
			: fetches?.last_fetch_at
				? t("system.lastFetch", {
						time: formatDate(fetches.last_fetch_at, timeZone, locale),
					})
				: t("system.neverFetched");
	const articles = fetches?.articles ?? 0;
	return (
		<li className={card.item}>
			<div className={card.heading}>
				<SourceIcon kind={source.kind} src={source.icon_url} />
				<PlainButton className={`${card.name} ${styles.open}`} onPress={onOpen}>
					<span dir="auto">{sourceName(source)}</span>
				</PlainButton>
				{state && (
					<span className={state === "failing" ? card.bad : card.badge}>
						{t(`source.${state}`)}
					</span>
				)}
			</div>
			<p className={card.detail}>
				{isLoading ? (
					"\u00a0"
				) : (
					<>
						{lastFetch && `${lastFetch} · `}
						{plural("system.articles", articles, {
							count: articles.toLocaleString(locale),
						})}
					</>
				)}
			</p>
			{(stats || isLoadingStats) && (
				<p className={card.detail}>
					{stats ? statsLine(stats, locale) : "\u00a0"}
				</p>
			)}
			{fetches?.as_browser && (
				<p className={card.detail}>{t("system.asBrowser")}</p>
			)}
			{source.last_error && (
				<p className={state === "failing" ? card.error : card.detail}>
					{source.last_error}
				</p>
			)}
		</li>
	);
}
