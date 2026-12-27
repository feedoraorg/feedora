// SPDX-License-Identifier: AGPL-3.0-only

import type { FeedList } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { DialogActions } from "../../ui/Dialog";
import { Switch } from "../../ui/Switch";
import { TextField } from "../../ui/TextField";
import { showToast } from "../../ui/toasts";
import { copyText } from "../reader/clipboard";
import {
	feedAddress,
	feedOf,
	useListFeedChanges,
	useListFeeds,
} from "./listFeeds";

/** The Feed address dialog's content: the Publish as a feed switch, then the
    address, Copy and New address (product §13). */
export function FeedAddress({
	list,
	onClose: close,
}: {
	list: FeedList;
	onClose: () => void;
}) {
	const feeds = useListFeeds();
	const feed = feedOf(feeds.data, list);
	const { publish, newAddress, turnOff } = useListFeedChanges();
	const isBusy = publish.isPending || newAddress.isPending || turnOff.isPending;
	const failed = () => showToast(t("listFeed.failed"));
	return (
		<>
			<p>{t("listFeed.help")}</p>
			<Switch
				isSelected={!!feed}
				isDisabled={!feeds.data || isBusy}
				onChange={(on) =>
					on
						? publish.mutate(list, { onError: failed })
						: feed && turnOff.mutate(feed.id, { onError: failed })
				}
			>
				{t("listFeed.publish")}
			</Switch>
			{feed && (
				<TextField
					label={t("listFeed.address")}
					description={t("listFeed.warning")}
					value={feedAddress(feed.url)}
					isReadOnly
				/>
			)}
			<DialogActions>
				{feed && (
					<Button
						isDisabled={isBusy}
						onPress={() =>
							newAddress.mutate(feed.id, {
								onSuccess: () => showToast(t("listFeed.moved")),
								onError: failed,
							})
						}
					>
						{t("listFeed.newAddress")}
					</Button>
				)}
				<Button onPress={close}>{t("listFeed.close")}</Button>
				{feed && (
					<Button
						variant="primary"
						onPress={() =>
							void copyText(feedAddress(feed.url), t("listFeed.copied"))
						}
					>
						{t("listFeed.copy")}
					</Button>
				)}
			</DialogActions>
		</>
	);
}
