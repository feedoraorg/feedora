import { lazy, Suspense, useState } from "react";
import type { SavedSearch } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Dialog, DialogTrigger } from "../../ui/Dialog";
import { IconButton } from "../../ui/IconButton";
import { SlidersIcon } from "../../ui/icons/icons";
import { LoadFailed } from "../settings/SettingsPage";
import { useSavedSearches } from "./savedSearches";

// Loaded when first opened: most visits only read the list.
const EditSavedSearch = lazy(() =>
	import("./EditSavedSearch").then(
		(module) => ({ default: module.EditSavedSearch }),
		() => ({ default: LoadFailed }),
	),
);

/** The saved view's Edit button and dialog: name, words, source, delete. */
export function SavedSearchButton({ id }: { id: number }) {
	const found = useSavedSearches().data?.find((search) => search.id === id);
	// The last one known: an open dialog keeps its fields when the saved
	// search leaves the list, deleted here or elsewhere.
	const [saved, setSaved] = useState<SavedSearch | undefined>(found);
	if (found && found !== saved) setSaved(found);
	return (
		<DialogTrigger>
			<IconButton
				label={t("savedSearch.open")}
				icon={<SlidersIcon />}
				isDisabled={!found}
			/>
			<Dialog title={t("savedSearch.title")}>
				{(close) =>
					saved && (
						<Suspense fallback={<p>{t("savedSearch.loading")}</p>}>
							<EditSavedSearch saved={saved} onClose={close} />
						</Suspense>
					)
				}
			</Dialog>
		</DialogTrigger>
	);
}
