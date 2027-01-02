// SPDX-License-Identifier: AGPL-3.0-only

import { useEffect, useRef } from "react";
import { refreshShown } from "../../app/queryClient";
import { t } from "../../lib/i18n";
import { Banner } from "../../ui/Banner";
import styles from "./StatusBanners.module.css";
import { isNewVersion } from "./status";
import { useStatusPoll } from "./useStatus";

/** The connection and new-version banners, top center over the content. Runs
    the status poll. */
export function StatusBanners() {
	const { data, isUnreachable } = useStatusPoll();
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

/** Reads again what the page shows once Feedora answers again. */
function useRefreshOnReconnect(isUnreachable: boolean) {
	const wasUnreachable = useRef(false);
	useEffect(() => {
		if (wasUnreachable.current && !isUnreachable) void refreshShown();
		wasUnreachable.current = isUnreachable;
	}, [isUnreachable]);
}
