// SPDX-License-Identifier: AGPL-3.0-only

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { t } from "../../lib/i18n";
import { Banner } from "../../ui/Banner";
import { isLoadedList } from "../list/items";
import styles from "./StatusBanners.module.css";
import { isNewVersion, STATUS_KEY } from "./status";
import { useStatus } from "./useStatus";

/** The connection and new-version banners, top center over the content. Runs
    the status poll. */
export function StatusBanners() {
	const { data, isUnreachable } = useStatus();
	useRefreshOnReconnect(isUnreachable);

	let banner = null;
	if (isUnreachable) {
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

/** Refetches every other query once Feedora answers again, except loaded
    lists, whose failed next page waits for Try again. */
function useRefreshOnReconnect(isUnreachable: boolean) {
	const queryClient = useQueryClient();
	const wasUnreachable = useRef(false);
	useEffect(() => {
		if (wasUnreachable.current && !isUnreachable) {
			void queryClient.invalidateQueries({
				predicate: (query) =>
					query.queryKey[0] !== STATUS_KEY[0] && !isLoadedList(query),
			});
		}
		wasUnreachable.current = isUnreachable;
	}, [isUnreachable, queryClient]);
}
