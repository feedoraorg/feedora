import { type ReactNode, useState } from "react";
import { navigate, type Route, routeUrl, useRoute } from "../../app/router";
import type { Source } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import {
	ActivityIcon,
	AlertIcon,
	BanIcon,
	HackerNewsIcon,
	InboxIcon,
	PauseIcon,
	RssIcon,
	SettingsIcon,
	StarIcon,
} from "../../ui/icons/icons";
import { NavLink } from "../../ui/NavLink";
import { SearchField } from "../../ui/SearchField";
import { type SourceState, sourceState } from "../sources/sources";
import { useSources } from "../sources/useSources";
import { useStatus } from "../status/useStatus";
import styles from "./Sidebar.module.css";

const KIND_ICONS: Record<Source["kind"], () => ReactNode> = {
	rss: RssIcon,
	hn: HackerNewsIcon,
};

const STATE_ICONS: Record<SourceState, () => ReactNode> = {
	failing: AlertIcon,
	paused: PauseIcon,
	gone: BanIcon,
};

/** Search, the views with their counts, the sources and the app's pages.
    `onNavigate` runs when any of them is opened. */
export function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
	const route = useRoute();
	const status = useStatus().data;
	const sources = useSources().data ?? [];
	const counts = new Map(status?.unread.sources.map((s) => [s.id, s.count]));
	const now = Date.now();
	// The box shows the search view's query, and keeps what is typed until
	// the query changes.
	const q = route.view === "search" ? route.q : "";
	const [query, setQuery] = useState(q);
	const [shownQ, setShownQ] = useState(q);
	if (q !== shownQ) {
		setShownQ(q);
		setQuery(q);
	}

	// For views without an id, current with or without an open article.
	const link = (to: Route, icon: ReactNode, name: ReactNode, count = 0) => (
		<li>
			<NavLink
				href={routeUrl(to)}
				icon={icon}
				count={count}
				isCurrent={route.view === to.view}
				onPress={onNavigate}
			>
				{name}
			</NavLink>
		</li>
	);

	return (
		<nav aria-label={t("pane.sidebar")} className={styles.sidebar}>
			<p className={styles.appName}>{t("app.name")}</p>
			<SearchField
				label={t("search.label")}
				placeholder={t("search.placeholder")}
				value={query}
				onChange={setQuery}
				onSubmit={(value) => {
					const words = value.trim();
					if (!words) return;
					navigate({ view: "search", q: words, itemId: null });
					onNavigate?.();
				}}
			/>
			<ul className={styles.list}>
				{link(
					{ view: "stream", itemId: null },
					<InboxIcon />,
					<span>{t("view.stream")}</span>,
					status?.unread.stream,
				)}
				{link(
					{ view: "starred", itemId: null },
					<StarIcon />,
					<span>{t("view.starred")}</span>,
					status?.starred,
				)}
			</ul>
			<h2 className={styles.heading}>{t("sidebar.sources")}</h2>
			<ul className={styles.list}>
				{sources.map((source) => {
					const KindIcon = KIND_ICONS[source.kind];
					const state = sourceState(source, now);
					const StateIcon = state && STATE_ICONS[state];
					return (
						<li key={source.id}>
							<NavLink
								href={routeUrl({ view: "source", id: source.id, itemId: null })}
								icon={<KindIcon />}
								count={counts.get(source.id)}
								isCurrent={route.view === "source" && route.id === source.id}
								onPress={onNavigate}
							>
								<span dir="auto">{source.title}</span>
								{StateIcon && (
									<span
										role="img"
										aria-label={t(`source.${state}`)}
										className={styles.state}
									>
										<StateIcon />
									</span>
								)}
							</NavLink>
						</li>
					);
				})}
			</ul>
			<ul className={`${styles.list} ${styles.footer}`}>
				{link(
					{ view: "settings", section: "" },
					<SettingsIcon />,
					<span>{t("view.settings")}</span>,
				)}
				{link(
					{ view: "system" },
					<ActivityIcon />,
					<span>{t("view.system")}</span>,
				)}
			</ul>
		</nav>
	);
}
