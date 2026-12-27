// SPDX-License-Identifier: AGPL-3.0-only

import { Suspense } from "react";
import type { Source } from "../../lib/apiTypes";
import { IS_DEMO } from "../../lib/demo";
import { t } from "../../lib/i18n";
import { whenOpened } from "../../lib/whenOpened";
import { Dialog, DialogTrigger } from "../../ui/Dialog";
import { IconButton } from "../../ui/IconButton";
import { PlusIcon } from "../../ui/icons/icons";
import { announceSaved } from "../pages/saved";
import { LoadFailed } from "../settings/SettingsPage";

// Loaded when first opened: few visits add a source.
const AddSourceForm = whenOpened(
	() => import("./AddSourceForm").then((m) => m.AddSourceForm),
	LoadFailed,
);

/** "+" beside the sidebar's Sources heading, which opens the paste, preview and add dialog, which also
    saves a page as an article. */
export function AddSourceButton({
	onAdded,
	onSaved,
}: {
	onAdded: (source: Source) => void;
	/** Runs once a page is saved, after its notice shows. */
	onSaved?: () => void;
}) {
	return (
		<DialogTrigger>
			<IconButton
				label={t("addSource.open")}
				icon={<PlusIcon />}
				isDisabled={IS_DEMO}
			/>
			<Dialog title={t("addSource.title")} isSteady>
				{(close) => (
					<Suspense fallback={<p>{t("savedSearch.loading")}</p>}>
						<AddSourceForm
							autoFocus
							onCancel={close}
							onAdded={(source) => {
								close();
								onAdded(source);
							}}
							onSaved={(saved) => {
								close();
								announceSaved(saved);
								onSaved?.();
							}}
						/>
					</Suspense>
				)}
			</Dialog>
		</DialogTrigger>
	);
}
