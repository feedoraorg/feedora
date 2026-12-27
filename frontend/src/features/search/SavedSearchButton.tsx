// SPDX-License-Identifier: AGPL-3.0-only

import { Suspense, useState } from "react";
import type { SavedSearch } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { whenOpened } from "../../lib/whenOpened";
import { Dialog } from "../../ui/Dialog";
import { LoadFailed } from "../settings/SettingsPage";
import { useSavedSearches } from "./savedSearches";

// Loaded when first opened: most visits only read the list.
const EditSavedSearch = whenOpened(
	() => import("./EditSavedSearch").then((m) => m.EditSavedSearch),
	LoadFailed,
);

/** The saved view's Edit dialog, opened from its header: name, words,
    source, delete. */
export function SavedSearchDialog({
	id,
	isOpen,
	onOpenChange,
}: {
	id: number;
	isOpen: boolean;
	onOpenChange: (isOpen: boolean) => void;
}) {
	const found = useSavedSearches().data?.find((search) => search.id === id);
	// The last one known: an open dialog keeps its fields when the saved
	// search leaves the list, deleted here or elsewhere.
	const [saved, setSaved] = useState<SavedSearch | undefined>(found);
	if (found && found !== saved) setSaved(found);
	return (
		<Dialog
			title={t("savedSearch.title")}
			isOpen={isOpen && !!saved}
			onOpenChange={onOpenChange}
		>
			{(close) =>
				saved && (
					<Suspense fallback={<p>{t("savedSearch.loading")}</p>}>
						<EditSavedSearch saved={saved} onClose={close} />
					</Suspense>
				)
			}
		</Dialog>
	);
}
