// SPDX-License-Identifier: AGPL-3.0-only

import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { showToast } from "../../ui/toasts";
import { copyText } from "../reader/clipboard";
import { Group, Row } from "../settings/Rows";
import styles from "../settings/Settings.module.css";
import { feedAddress, useListFeedChanges, useListFeeds } from "./listFeeds";

/** Settings › Account › Published feeds: every list published as a feed, to
    copy its address or turn it off (product §13). */
export function PublishedFeeds() {
	const feeds = useListFeeds().data;
	const { turnOff } = useListFeedChanges();
	if (!feeds) return null;
	return (
		<Group
			title={t("listFeed.published")}
			description={
				feeds.length ? t("listFeed.publishedHelp") : t("listFeed.none")
			}
		>
			{feeds.length > 0 &&
				feeds.map((feed) => (
					<Row key={feed.id} label={feed.name ?? t("view.starred")}>
						{(labels) => (
							<div className={styles.buttons}>
								<Button
									aria-describedby={labels["aria-labelledby"]}
									onPress={() =>
										void copyText(feedAddress(feed.url), t("listFeed.copied"))
									}
								>
									{t("listFeed.copyAddress")}
								</Button>
								<Button
									variant="dangerOutline"
									aria-describedby={labels["aria-labelledby"]}
									isDisabled={turnOff.isPending}
									onPress={() =>
										turnOff.mutate(feed.id, {
											onError: () => showToast(t("listFeed.failed")),
										})
									}
								>
									{t("listFeed.turnOff")}
								</Button>
							</div>
						)}
					</Row>
				))}
		</Group>
	);
}
