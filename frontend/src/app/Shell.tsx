import type { ReactNode } from "react";
import { StatusBanners } from "../features/status/StatusBanners";
import { t } from "../lib/i18n";
import { useRoute } from "./router";
import styles from "./Shell.module.css";

export function Shell() {
	const route = useRoute();
	if ("itemId" in route) {
		return (
			<WithSidebar>
				<main
					className={styles.panes}
					data-reader={route.itemId === null ? "closed" : "open"}
				>
					<section className={styles.list} aria-label={t("pane.list")} />
					<section className={styles.reader} aria-label={t("pane.reader")}>
						{route.itemId === null && (
							<p className={styles.empty}>{t("reader.empty")}</p>
						)}
					</section>
				</main>
			</WithSidebar>
		);
	}
	const title = <h1>{t(`view.${route.view}`)}</h1>;
	if (route.view === "login" || route.view === "setup") {
		return <main className={styles.single}>{title}</main>;
	}
	return (
		<WithSidebar>
			<main className={styles.page}>{title}</main>
		</WithSidebar>
	);
}

function WithSidebar({ children }: { children: ReactNode }) {
	return (
		<div className={styles.shell}>
			<nav className={styles.sidebar} aria-label={t("pane.sidebar")}>
				<p className={styles.appName}>{t("app.name")}</p>
			</nav>
			{children}
			<StatusBanners />
		</div>
	);
}
