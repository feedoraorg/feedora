// SPDX-License-Identifier: AGPL-3.0-only

import { Suspense } from "react";
import type { FeedList } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { whenOpened } from "../../lib/whenOpened";
import { Dialog } from "../../ui/Dialog";
import { LoadFailed } from "../settings/SettingsPage";

// Loaded when first opened: most visits only read the list.
const FeedAddress = whenOpened(
	() => import("./FeedAddress").then((m) => m.FeedAddress),
	LoadFailed,
);

/** Feed address…: publishes the list as a feed for any feed reader, shows its
    address, gives it a new one or turns it off (product §13). */
export function FeedAddressDialog({
	list,
	isOpen,
	onOpenChange,
}: {
	list: FeedList;
	isOpen: boolean;
	onOpenChange: (isOpen: boolean) => void;
}) {
	return (
		<Dialog
			title={t("listFeed.title")}
			isOpen={isOpen}
			onOpenChange={onOpenChange}
		>
			{(close) => (
				<Suspense fallback={<p>{t("savedSearch.loading")}</p>}>
					<FeedAddress list={list} onClose={close} />
				</Suspense>
			)}
		</Dialog>
	);
}
