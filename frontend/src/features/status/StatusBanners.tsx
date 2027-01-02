// SPDX-License-Identifier: AGPL-3.0-only

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { pollStatus, refreshShown } from "../../app/queryClient";
import { t } from "../../lib/i18n";
import { Banner } from "../../ui/Banner";
import { isOfflineOn } from "../offline/device";
import { useIsAway } from "../offline/reach";
import { showKeptStatus } from "./keptStatus";
import styles from "./StatusBanners.module.css";
import { isNewVersion, STATUS_KEY } from "./status";
import { useStatusPoll } from "./useStatus";

/** The connection and new-version banners, top center over the content. Runs
    the status poll. */
export function StatusBanners() {
	const { data, isUnreachable } = useStatusPoll();
	const isAway = useIsAway();
	useRefreshOnReconnect(isUnreachable || isAway);
	useStatusAway(isAway);

	let banner = null;
	if (isAway) {
		// Seen in the sidebar (OfflineMark).
		banner = <span className={styles.away}>{t("offline.mark")}</span>;
	} else if (isUnreachable) {
		banner = <Banner>{t("banner.unreachable")}</Banner>;
	} else if (
		// The demo's recorded status names the version it was recorded from.
		import.meta.env.MODE !== "demo" &&
		isNewVersion(data?.version, import.meta.env.FEEDORA_VERSION)
	) {
		// Never reloads by itself: the user may be reading or typing.
		banner = (
			<Banner
				action={{
					label: t("banner.reload"),
					onPress: () => window.location.reload(),
				}}
			>
				{t("banner.newVersion")}
			</Banner>
		);
	}
	// Always mounted, so that screen readers announce what appears in it.
	return (
		<div
			role="status"
			aria-label={t("banner.region")}
			className={styles.region}
		>
			{banner}
		</div>
	);
}

/** While Feedora is away: the status kept to read offline, and Feedora asked
    for at once, then as soon as the network or the page is back. */
function useStatusAway(isAway: boolean) {
	const queryClient = useQueryClient();
	useEffect(() => {
		if (!isAway) return;
		void showKeptStatus(queryClient);
		void pollStatus();
		const ask = () => {
			if (document.visibilityState === "visible")
				void queryClient.refetchQueries({ queryKey: STATUS_KEY });
		};
		window.addEventListener("online", ask);
		document.addEventListener("visibilitychange", ask);
		return () => {
			window.removeEventListener("online", ask);
			document.removeEventListener("visibilitychange", ask);
		};
	}, [isAway, queryClient]);
}

/** Sends the changes made meanwhile, where there is offline reading. */
async function sendKept() {
	if (!isOfflineOn()) return;
	try {
		await (await import("../offline/changes")).sendChanges();
	} catch {
		// Not loaded: the next time sends them.
	}
}

/** Reads again what the page shows once Feedora answers again. */
function useRefreshOnReconnect(isUnreachable: boolean) {
	const wasUnreachable = useRef(false);
	useEffect(() => {
		if (wasUnreachable.current && !isUnreachable)
			void sendKept().then(refreshShown);
		wasUnreachable.current = isUnreachable;
	}, [isUnreachable]);
}
