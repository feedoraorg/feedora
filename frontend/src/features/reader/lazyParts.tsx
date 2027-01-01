// SPDX-License-Identifier: AGPL-3.0-only

import { type ComponentProps, useEffect } from "react";
import { t } from "../../lib/i18n";
import { whenOpened } from "../../lib/whenOpened";
import { Dialog } from "../../ui/Dialog";
import { showToast } from "../../ui/toasts";
import type { HighlightLayerProps } from "../highlights/HighlightLayer";
import { LoadFailed } from "../settings/SettingsPage";

type OpenState = Pick<
	ComponentProps<typeof Dialog>,
	"title" | "isOpen" | "onOpenChange"
>;

function PartFailed(state: OpenState) {
	return (
		<Dialog {...state}>
			<LoadFailed />
		</Dialog>
	);
}

// Its own chunk, loaded when the chat first opens, and before that once the
// browser is idle (architecture §14).
export const loadChat = () => import("../chat/ChatDrawer");
export const ChatDrawer = whenOpened(
	() => loadChat().then((m) => m.ChatDrawer),
	({ isOpen, onOpenChange }) => (
		<PartFailed
			title={t("chat.title")}
			isOpen={isOpen}
			onOpenChange={onOpenChange}
		/>
	),
);

// Its own chunk, loaded with the first article's text and before that once
// the browser is idle: the initial bundle has no room for it. Without it an
// article reads as one with no highlights, which is said if it has some.
export const loadHighlights = () => import("../highlights/HighlightLayer");
export const HighlightLayer = whenOpened(
	() => loadHighlights().then((m) => m.HighlightLayer),
	HighlightsFailed,
);

function HighlightsFailed({ item }: HighlightLayerProps) {
	const isMissed = item.highlights.length > 0;
	// Each article is mounted anew (Reader): said once for each.
	useEffect(() => {
		if (!isMissed) return;
		showToast(t("highlights.loadFailed"), {
			action: {
				label: t("banner.reload"),
				onAction: () => window.location.reload(),
			},
		});
	}, [isMissed]);
	return null;
}

// Its own chunk, loaded when Translate to… is first chosen: its select is
// in no other chunk the reader loads.
export const TranslateDialog = whenOpened(
	() => import("../translation/TranslateDialog").then((m) => m.TranslateDialog),
	({ isOpen, onOpenChange }) => (
		<PartFailed
			title={t("translation.dialog")}
			isOpen={isOpen}
			onOpenChange={onOpenChange}
		/>
	),
);
