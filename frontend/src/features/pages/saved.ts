import { navigate } from "../../app/router";
import type { SavedPage } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { showToast } from "../../ui/toasts";

/** "Saved · Open", or "Already in Feedora · Open" for a page that was already
    an article; Open shows it in Saved pages. */
export function announceSaved(saved: SavedPage): void {
	showToast(t(saved.known ? "pages.known" : "pages.saved"), {
		action: {
			label: t("toast.open"),
			onAction: () =>
				navigate({
					view: "source",
					id: saved.source.id,
					itemId: saved.item_id,
				}),
		},
	});
}
