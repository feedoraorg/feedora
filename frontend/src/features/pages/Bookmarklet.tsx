// SPDX-License-Identifier: AGPL-3.0-only

import { t } from "../../lib/i18n";
import { BookmarkletButton } from "../../ui/Button";
import { showToast } from "../../ui/toasts";
import { Group, Row } from "../settings/Rows";
import { bookmarklet } from "./saved";

/** Settings' Save to Feedora group: how to save from other apps, and the
    bookmarklet where it can be dragged to a bookmarks bar, as with a mouse.
    A touch screen shows only the how: Android's share sheet, or a paste. */
export function SaveToFeedora() {
	const canDrag = matchMedia("(pointer: fine)").matches;
	return (
		<Group
			title={t("bookmarklet.title")}
			description={t("bookmarklet.description")}
		>
			{canDrag && (
				<Row label={t("bookmarklet.drag")} help={t("bookmarklet.dragHelp")}>
					{() => (
						<BookmarkletButton
							code={bookmarklet(location.origin)}
							onPress={() => showToast(t("bookmarklet.dragInstead"))}
						>
							{t("bookmarklet.name")}
						</BookmarkletButton>
					)}
				</Row>
			)}
		</Group>
	);
}
