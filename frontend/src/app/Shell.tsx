import { type ReactNode, useEffect } from "react";
import { listViewOf } from "../features/list/items";
import { ListPane } from "../features/list/ListPane";
import { Sidebar } from "../features/sidebar/Sidebar";
import { useSources } from "../features/sources/useSources";
import { StatusBanners } from "../features/status/StatusBanners";
import { useStatus } from "../features/status/useStatus";
import { t } from "../lib/i18n";
import { Drawer } from "../ui/Drawer";
import { IconButton } from "../ui/IconButton";
import { PanelLeftIcon } from "../ui/icons/icons";
import { filterKey } from "./boot";
import { type Route, routeUrl, useRoute } from "./router";
import styles from "./Shell.module.css";
import { documentTitle, unreadCount, viewName } from "./title";
import { useSidebar } from "./useSidebar";

export function Shell() {
	const route = useRoute();
	if (route.view === "login" || route.view === "setup") {
		return <SinglePage route={route} />;
	}
	return <Panes route={route} />;
}

/** Sign-in and setup: no sidebar, and no requests that need a session. */
function SinglePage({ route }: { route: Route }) {
	const name = viewName(route);
	useDocumentTitle(documentTitle(name, 0));
	return (
		<main className={styles.single}>
			<h1>{name}</h1>
		</main>
	);
}

function Panes({ route }: { route: Route }) {
	const sources = useSources().data;
	const status = useStatus().data;
	const name = viewName(route, sources);
	useDocumentTitle(documentTitle(name, unreadCount(route, status)));
	const sidebar = useSidebar(routeUrl(route));

	const header = (controls?: ReactNode) => (
		<header ref={sidebar.headerRef} className={styles.header}>
			<IconButton
				label={t(sidebar.isShown ? "sidebar.hide" : "sidebar.show")}
				icon={<PanelLeftIcon />}
				onPress={sidebar.toggle}
			/>
			{/* A source's name is known once the sources load. */}
			{name && (
				<h1 className={styles.title} dir="auto">
					{name}
				</h1>
			)}
			{controls && <div className={styles.controls}>{controls}</div>}
		</header>
	);

	let content: ReactNode;
	if ("itemId" in route) {
		const view = listViewOf(route);
		content = (
			<main
				className={styles.panes}
				data-reader={route.itemId === null ? "closed" : "open"}
			>
				{view ? (
					<ListPane
						// Another view starts at the top of a new pane.
						key={filterKey(view)}
						route={route}
						view={view}
						header={header}
						className={styles.list}
					/>
				) : (
					<section className={styles.list} aria-label={t("pane.list")}>
						{header()}
					</section>
				)}
				<section className={styles.reader} aria-label={t("pane.reader")}>
					{route.itemId === null && (
						<p className={styles.empty}>{t("reader.empty")}</p>
					)}
				</section>
			</main>
		);
	} else {
		content = <main className={styles.page}>{header()}</main>;
	}

	return (
		<div
			className={styles.shell}
			data-sidebar={sidebar.isCollapsed ? "collapsed" : "shown"}
		>
			{/* Rendered only when shown: on a phone the hidden sidebar's render
			    alone made a long task (Lighthouse TBT 70-220 ms, else 20 ms). */}
			{sidebar.isPane && (
				<div ref={sidebar.paneRef} className={styles.sidebar}>
					<Sidebar />
				</div>
			)}
			<Drawer
				label={t("pane.sidebar")}
				isOpen={sidebar.isDrawerOpen}
				onOpenChange={sidebar.setDrawerOpen}
			>
				<Sidebar onNavigate={() => sidebar.setDrawerOpen(false)} />
			</Drawer>
			{content}
			<StatusBanners />
		</div>
	);
}

function useDocumentTitle(title: string) {
	useEffect(() => {
		document.title = title;
	}, [title]);
}
